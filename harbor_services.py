"""Run supported Actions service images in isolated per-job filesystems, inside the offline runner."""
import hashlib
import json
import re
import shlex
import subprocess

from workflow_plan import Unsupported


# Trusted official images. Preserve their entrypoint, distribution, extensions and data initialization.
KINDS = {
    "postgres": ("postgres", 5432),
    "pgvector/pgvector": ("postgres", 5432),
    "ankane/pgvector": ("postgres", 5432),
    "postgis/postgis": ("postgres", 5432),
    "timescale/timescaledb": ("postgres", 5432),
    "redis": ("redis", 6379),
    "valkey": ("redis", 6379),
    "valkey/valkey": ("redis", 6379),
    "mysql": ("mysql", 3306),
    "mariadb": ("mariadb", 3306),
    "clickhouse": ("clickhouse", 9000),
    "clickhouse/clickhouse-server": ("clickhouse", 9000),
    "rabbitmq": ("rabbitmq", 5672),
    "memcached": ("memcached", 11211),
}
ENV_KEYS = {
    "postgres": {"POSTGRES_DB", "POSTGRES_USER", "POSTGRES_PASSWORD", "POSTGRES_HOST_AUTH_METHOD",
                 "POSTGRES_INITDB_ARGS", "POSTGRES_INITDB_WALDIR", "PGDATA"},
    "redis": set(),
    "mysql": {"MYSQL_DATABASE", "MYSQL_USER", "MYSQL_PASSWORD", "MYSQL_ROOT_PASSWORD",
              "MYSQL_ROOT_HOST", "MYSQL_ALLOW_EMPTY_PASSWORD"},
    "mariadb": {"MARIADB_DATABASE", "MARIADB_USER", "MARIADB_PASSWORD", "MARIADB_ROOT_PASSWORD",
                "MARIADB_ROOT_HOST", "MARIADB_ALLOW_EMPTY_ROOT_PASSWORD", "MARIADB_RANDOM_ROOT_PASSWORD",
                "MYSQL_DATABASE", "MYSQL_USER", "MYSQL_PASSWORD", "MYSQL_ROOT_PASSWORD",
                "MYSQL_ROOT_HOST", "MYSQL_ALLOW_EMPTY_PASSWORD"},
    "clickhouse": {"CLICKHOUSE_DB", "CLICKHOUSE_USER", "CLICKHOUSE_PASSWORD",
                   "CLICKHOUSE_DEFAULT_ACCESS_MANAGEMENT"},
    "rabbitmq": {"RABBITMQ_DEFAULT_USER", "RABBITMQ_DEFAULT_PASS", "RABBITMQ_DEFAULT_VHOST"},
    "memcached": set(),
}
DEFAULT_PROBES = {
    "postgres": ["pg_isready"],
    "redis": ["redis-cli", "ping"],
    "mysql": ["mysqladmin", "ping"],
    "mariadb": ["mariadb-admin", "ping"],
    "clickhouse": ["clickhouse-client", "-q", "SELECT 1"],
    "rabbitmq": ["rabbitmq-diagnostics", "-q", "ping"],
    "memcached": ["memcached", "-V"],
}
PORT = re.compile(r"\$\{\{\s*job\.services\.([\w-]+)\.ports\[(['\"]?)(\d+)\2\]\s*\}\}")


def health_config(options, kind):
    if not (options or "").strip():
        return {"command": list(DEFAULT_PROBES[kind]), "interval": 5, "timeout": 10, "retries": 15}
    try:
        args = iter(shlex.split(options))
        parsed = {}
        for arg in args:
            key, sep, value = arg.partition("=")
            if key in parsed or key not in {"--health-cmd", "--health-interval", "--health-timeout", "--health-retries"}:
                raise Unsupported("unsupported service container option " + key)
            parsed[key] = value if sep else next(args)
        command = shlex.split(parsed["--health-cmd"])
    except Unsupported:
        raise
    except (KeyError, StopIteration, ValueError) as exc:
        raise Unsupported("explicit and supported service health check required") from exc
    # None of these commands are passed to a shell. Only well-understood local probes can be translated.
    joined = " ".join(command)
    if kind == "redis":
        supported = [s.lower() for s in command] in (["redis-cli", "ping"], ["valkey-cli", "ping"])
    elif kind == "postgres":
        supported = bool(re.fullmatch(
            r"pg_isready(?: (?:-q|-(?:U|d|h|p) [A-Za-z0-9_.-]+|--(?:username|dbname|host|port)=[A-Za-z0-9_.-]+))*",
            joined))
    elif kind in ("mysql", "mariadb"):
        supported = bool(re.fullmatch(
            r"(?:mysqladmin|mariadb-admin) ping(?: --silent)?(?: -h ?(?:127\.0\.0\.1|localhost))?"
            r"(?: -P ?3306)?(?: -u ?[A-Za-z0-9_]+)?(?: -p[A-Za-z0-9_.-]*)?",
            joined))
    elif kind == "clickhouse":
        supported = command in (["clickhouse-client", "-q", "SELECT 1"], ["clickhouse-client", "--query", "SELECT 1"])
    elif kind == "rabbitmq":
        supported = command in (
            ["rabbitmq-diagnostics", "-q", "ping"],
            ["rabbitmq-diagnostics", "ping"],
            ["rabbitmq-diagnostics", "check_port_connectivity"],
            ["rabbitmqctl", "status"],
        )
    elif kind == "memcached":
        supported = command in (["memcached", "-V"], ["memcached", "--version"])
    else:
        supported = False
    if not supported:
        raise Unsupported("unsupported historical service health command for " + kind)
    result = {"command": command}
    for field, default in (("interval", "30s"), ("timeout", "30s"), ("retries", "3")):
        value = parsed.get("--health-" + field, default)
        if not re.fullmatch(r"[1-9]\d{0,2}" + ("" if field == "retries" else "s"), value):
            raise Unsupported("unsupported service health " + field)
        result[field] = int(value.rstrip("s"))
    return result


def service_plan(raw):
    if not isinstance(raw, dict) or not raw:
        raise Unsupported("expected static service definitions")
    out = []
    used_ports = set()
    for name, spec in raw.items():
        if (not re.fullmatch(r"[a-zA-Z_][\w-]*", name) or not isinstance(spec, dict)
                or set(spec) - {"image", "ports", "env", "options"}):
            raise Unsupported("unsupported service declaration")
        ref = spec.get("image", "")
        image_names = "|".join(re.escape(k) for k in sorted(KINDS, key=len, reverse=True))
        image = re.fullmatch(rf"({image_names})(?::[A-Za-z0-9_][\w.-]*)?(?:@sha256:[a-f0-9]{{64}})?", ref)
        if not image:
            raise Unsupported("unsupported service image " + ref)
        kind, port = KINDS[image[1]]
        # A single offline loopback is shared with the workflow. Only one-to-one port maps are equivalent.
        if spec.get("ports") not in ([f"{port}:{port}"], [f"127.0.0.1:{port}:{port}"]) or port in used_ports:
            raise Unsupported("unsupported or conflicting local service TCP port")
        used_ports.add(port)
        env = spec.get("env", {})
        if (not isinstance(env, dict) or set(env) - ENV_KEYS[kind] or
                any(not isinstance(v, str) or "${{" in v or "\x00" in v or "\n" in v for v in env.values())):
            raise Unsupported("unsupported service environment or secret reference")
        out.append(dict(name=name, image=ref, kind=kind, port=port, env=dict(env),
                        health=health_config(spec.get("options", ""), kind)))
    return out


def resolve_port_expressions(value, services):
    ports = {(s["name"], str(s["port"])): str(s["port"]) for s in services}
    if isinstance(value, dict):
        return {k: resolve_port_expressions(v, services) for k, v in value.items()}
    if isinstance(value, list):
        return [resolve_port_expressions(v, services) for v in value]
    if isinstance(value, str):
        return PORT.sub(lambda m: ports.get((m[1], m[3]), m[0]), value)
    return value


def prefix(ref):
    return "/opt/harbor-services/" + hashlib.sha256(ref.encode()).hexdigest()[:24]


def image_config(digest):
    result = subprocess.run(["docker", "image", "inspect", "--format", "{{json .Config}}", digest],
                            check=True, text=True, capture_output=True, timeout=20)
    return json.loads(result.stdout)


def image_layers(plan, context, base, log):
    refs = {s["image"]: s["kind"] for job in plan for s in job.get("services", [])}
    stages, copies, pins = [], [], {}
    for i, (ref, kind) in enumerate(sorted(refs.items())):
        digest = base(ref, log)
        if not re.fullmatch(r"[\w./:-]+@sha256:[0-9a-f]{64}", digest):
            raise Unsupported("service image lacks immutable registry digest")
        if "@" in ref and ref.split("@", 1)[1] != digest.split("@", 1)[1]:
            raise Unsupported("resolved service digest differs from the workflow pin: " + ref)
        cfg = image_config(digest)
        entry = cfg.get("Entrypoint") or []
        cmd = cfg.get("Cmd") or []
        expected = {
            "postgres": ("postgres",),
            "redis": ("redis-server", "valkey-server"),
            "mysql": ("mysqld",),
            "mariadb": ("mysqld", "mariadbd"),
            "clickhouse": ("/entrypoint.sh", ""),
            "rabbitmq": ("rabbitmq-server",),
            "memcached": ("memcached",),
        }[kind]
        valid_entry = entry[0] in (
            "docker-entrypoint.sh", "/usr/local/bin/docker-entrypoint.sh", "/entrypoint.sh"
        ) if entry else False
        valid_cmd = (len(cmd) == 1 and cmd[0] in expected) or (kind == "clickhouse" and not cmd)
        if not valid_entry or not valid_cmd or cfg.get("User", "") not in ("", "0", "root"):
            raise Unsupported("unrecognized service image entrypoint, command or user: " + ref)
        volumes = list(cfg.get("Volumes") or {})
        accepted = {
            "postgres": ("/var/lib/postgresql/data", "/var/lib/postgresql"),
            "redis": ("/data",),
            "mysql": ("/var/lib/mysql",),
            "mariadb": ("/var/lib/mysql",),
            "clickhouse": ("/var/lib/clickhouse",),
            "rabbitmq": ("/var/lib/rabbitmq",),
            "memcached": (),
        }
        if kind != "memcached" and (not volumes or not all(v in accepted[kind] or (kind == "clickhouse" and v == "/var/log/clickhouse-server") for v in volumes)):
            raise Unsupported("unrecognized service image data volume: " + ref)
        if cfg.get("WorkingDir", "") not in ("", "/", volumes[0]):
            raise Unsupported("unrecognized service image working directory: " + ref)
        root = prefix(ref)
        config = {"guest_env": cfg.get("Env", []), "guest_command": entry + cmd,
                  "guest_cwd": cfg.get("WorkingDir") or "/", "guest_volume": volumes[0]}
        data = []
        for name, value in config.items():
            if isinstance(value, list):
                data.append(name + "=(" + shlex.join(value) + ")")
            else:
                data.append(name + "=" + shlex.quote(value))
        (context / f"service-{i}.env").write_text("\n".join(data) + "\n")
        pins[ref] = digest
        stages.append(f"FROM {digest} AS service{i}")
        copies.extend([f"COPY --from=service{i} / {root}/root/", f"COPY service-{i}.env {root}/image.env"])
    if refs:
        (context / "service-runner.sh").write_text(RUNNER)
        copies.append("COPY service-runner.sh /opt/harbor-services/runner.sh")
    return stages, copies, pins


# PRoot runs the original distro's ELF loader, libraries, plugins and upstream entrypoint.
# It does not need a Docker socket, an external network, bind-mount privileges or nested Docker.
RUNNER = r'''service_open() {
    service_base=$(mktemp -d)
    chmod 711 "$service_base"
    service_pids=()
}
service_close() {
    local pid i
    for pid in "${service_pids[@]}"; do kill -TERM -- "-$pid" 2>/dev/null || :; done
    for i in {1..20}; do
        local alive=0
        for pid in "${service_pids[@]}"; do kill -0 -- "-$pid" 2>/dev/null && alive=1; done
        if [[ $alive == 0 ]]; then break; fi
        sleep 0.1
    done
    for pid in "${service_pids[@]}"; do
        kill -KILL -- "-$pid" 2>/dev/null || :
        wait "$pid" 2>/dev/null || :
    done
    rm -rf -- "$service_base"
}
service_start() {
    local prefix=$1 name=$2 kind=$3 port=$4 interval=$5 timeout=$6 retries=$7 n=$8
    shift 8
    local -a overrides=("${@:1:n}") cmd probe
    shift "$n"
    probe=("$@")
    local guest_cwd guest_volume
    local -a guest_env guest_command
    source "$prefix/image.env"
    local root="$prefix/root" state="$service_base/$name" identity uid gid sockets pid attempt ready=0
    case "$kind" in
      postgres) identity=postgres; sockets=/var/run/postgresql ;;
      redis) identity=$(awk -F: '$1=="valkey"||$1=="redis" {print $1; exit}' "$root/etc/passwd"); sockets= ;;
      mysql|mariadb) identity=mysql; sockets=/var/run/mysqld ;;
      clickhouse) identity=clickhouse; sockets=/var/run/clickhouse-server ;;
      rabbitmq) identity=rabbitmq; sockets= ;;
      memcached) identity=memcache; sockets= ;;
    esac
    # Fail on overlap instead of accepting a probe answered by another service.
    if (exec 3<>"/dev/tcp/127.0.0.1/$port") 2>/dev/null; then echo "service port $port in use"; return 1; fi
    uid=$(awk -F: -v u="$identity" '$1==u {print $3}' "$root/etc/passwd")
    gid=$(awk -F: -v u="$identity" '$1==u {print $4}' "$root/etc/passwd")
    [[ $uid =~ ^[1-9][0-9]*$ && $gid =~ ^[0-9]+$ ]] || return 1
    mkdir -p "$state"/{data,run,tmp}
    chmod 1777 "$state/tmp"
    chown -R "$uid:$gid" "$state"
    # Preserve service-owned paths outside declared volumes without leaking writes to the next job.
    cp -a --reflink=auto "$root" "$state/root"
    root="$state/root"
    cmd=(setpriv --reuid="$uid" --regid="$gid" --clear-groups env PROOT_NO_SECCOMP=1
         proot -r "$root" -w "$guest_cwd" -b /dev -b /proc -b /sys
         -b "$state/data:$guest_volume" -b "$state/tmp:/tmp")
    if [[ -n $sockets ]]; then cmd+=(-b "$state/run:$sockets"); fi
    # env(1) in the service distro resolves the original image PATH and admits only image/service settings.
    local -a extra_flags=()
    if [[ "$kind" == postgres ]]; then
        overrides+=("POSTGRES_INITDB_ARGS=--nosync")
        extra_flags=(-c fsync=off -c synchronous_commit=off -c full_page_writes=off)
    elif [[ "$kind" == mysql || "$kind" == mariadb ]]; then
        extra_flags=(--innodb-flush-log-at-trx-commit=0 --sync-binlog=0 --skip-log-bin --innodb-doublewrite=0)
    fi
    cmd+=(/usr/bin/env -i "${guest_env[@]}" "${overrides[@]}")
    setsid "${cmd[@]}" "${guest_command[@]}" "${extra_flags[@]}" >"$state/server.log" 2>&1 &
    pid=$!
    service_pids+=("$pid")
    for ((attempt=1;attempt<=retries;attempt++)); do
        sleep "$interval"
        kill -0 "$pid" 2>/dev/null || break
        # Upstream init scripts use a temporary socket-only server. Require the exposed TCP port as well.
        if (exec 3<>"/dev/tcp/127.0.0.1/$port") 2>/dev/null &&
           timeout -k 1 "$timeout" "${cmd[@]}" "${probe[@]}" >/dev/null 2>&1; then ready=1; break; fi
    done
    if [[ $ready != 1 ]]; then cat "$state/server.log"; echo "unhealthy service $name"; return 1; fi
}
'''


def startup(job, *, workspace=False):
    if not job.get("services"):
        return []
    cleanup = 'service_close; rm -rf -- "$work"' if workspace else "service_close"
    result = ["source /opt/harbor-services/runner.sh", "service_open",
              "trap " + shlex.quote('rc=$?; ' + cleanup + '; exit "$rc"') + " EXIT"]
    for service in job["services"]:
        health = service["health"]
        args = [prefix(service["image"]), service["name"], service["kind"], str(service["port"]),
                str(health["interval"]), str(health["timeout"]), str(health["retries"]), str(len(service["env"])),
                *(k + "=" + v for k, v in service["env"].items()), *health["command"]]
        result.append("service_start " + shlex.join(args))
    return result
