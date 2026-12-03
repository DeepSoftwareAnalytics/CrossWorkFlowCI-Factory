"""Reproduce supported setup-php and MySQL jobs inside a single offline Harbor container."""
import copy
import re
import shlex
import subprocess


def parse_mysql(services):
    from workflow_plan import Unsupported
    if not services:
        return None
    if len(services) != 1:
        raise Unsupported("multiple sidecar services require a service-network adapter")
    name, service = next(iter(services.items()))
    if set(service) - {"image", "ports", "env", "options"}:
        raise Unsupported("unsupported MySQL container options")
    image = service.get("image", "")
    if not re.fullmatch(r"mysql:5\.7(?:\.\d+)?(?:@sha256:[0-9a-f]{64})?", image):
        raise Unsupported("requires an adapter for service image " + image)
    ports = service.get("ports", [])
    match = re.fullmatch(r"([0-9]+):3306", ports[0]) if len(ports) == 1 else None
    if not match or not 1 <= int(match[1]) <= 65535:
        raise Unsupported("MySQL port mapping must identify the local TCP port")
    env = service.get("env", {})
    database = env.get("MYSQL_DATABASE", "")
    if (set(env) - {"MYSQL_DATABASE", "MYSQL_ALLOW_EMPTY_PASSWORD"}
        or not re.fullmatch(r"[A-Za-z0-9_]+", database)
        or env.get("MYSQL_ALLOW_EMPTY_PASSWORD", "").lower() not in {"true", "1", "yes"}):
        raise Unsupported("requires additional MySQL initialization settings")
    options = dict()
    for option in shlex.split(service.get("options", "")):
        key, delimiter, value = option.partition("=")
        if not delimiter or key in options:
            raise Unsupported("unsupported MySQL health check option " + option)
        options[key] = value
    if (set(options) - {"--health-cmd","--health-interval","--health-timeout","--health-retries"}
        or options.get("--health-cmd", "mysqladmin ping") != "mysqladmin ping"):
        raise Unsupported("custom MySQL health check semantics")
    for key in ("--health-interval", "--health-timeout"):
        if key in options and not re.fullmatch(r"[1-9][0-9]?s", options[key]):
            raise Unsupported("unsupported MySQL health check duration")
    if not re.fullmatch(r"[1-9][0-9]?", options.get("--health-retries","3")):
        raise Unsupported("unsupported MySQL health check retry count")
    return dict(name=name, image=image, port=int(match[1]), database=database,
                interval=int(options.get("--health-interval","30s")[:-1]),
                timeout=int(options.get("--health-timeout","30s")[:-1]),
                retries=int(options.get("--health-retries","3")))


def compile_job(wf, path, job_id, job, read_file, compile_plain):
    from workflow_plan import Unsupported
    job = copy.deepcopy(job)
    mysql = parse_mysql(job.pop("services", {}))
    steps = job["steps"]
    memory = None
    excluded = {}
    cache_producers = {}
    for i, step in enumerate(steps):
        action = step.get("uses", "").partition("@")[0]
        options = step.get("with", {})
        if action == "shivammathur/setup-php" and "ini-values" in options:
            setting = options.pop("ini-values")
            entries = [item.strip() for item in re.split(r"[,\n]+", setting) if item.strip()]
            if not entries or any(not re.fullmatch(r"[a-z_][a-z0-9_.]*=(?:-?[0-9]+[KMG]?|On|Off|true|false|0|1)", item, re.I)
                                  for item in entries):
                raise Unsupported("additional PHP ini setting needs a runtime adapter")
            memory = "\n".join(entries)
        line = step.get("run", "").strip()
        if re.fullmatch(r'echo "dir=\$\(composer config cache-files-dir\)" >> "?\$GITHUB_OUTPUT"?', line):
            producer = step.get("id")
            if not producer or not re.fullmatch(r"[A-Za-z0-9_-]+", producer):
                raise Unsupported("unknown Composer cache output")
            cache_producers[producer] = i
            step["run"] = line.replace("$GITHUB_OUTPUT", "$HARBOR_STEP_OUTPUT")
        if action in ("actions/cache", "actions/cache/restore", "actions/cache/save"):
            target = options.get("path", "")
            known_path = target == "/tmp/phpstan" or any(
                target == "${{ steps." + key + ".outputs.dir }}" for key in cache_producers)
            if (not known_path or step.get("id") or set(options) - {"path","key","restore-keys"}
                    or step.get("if","") not in ("", "${{ !cancelled() }}")):
                raise Unsupported("cache inputs or outputs are required by the workflow")
            excluded[i] = (step["uses"], "remote performance cache replaced by offline dependencies and a clean analysis cache")
            steps[i] = dict(name=step.get("name",step["uses"]), run=":")
        if mysql:
            expr = re.compile(r"\$\{\{\s*job\.services\."+re.escape(mysql["name"])+r"\.ports\[3306\]\s*\}\}")
            for key, value in step.get("env", {}).items():
                step["env"][key] = expr.sub(str(mysql["port"]), value)
    plans = compile_plain(wf,path,job_id,job,read_file)
    for plan in plans:
        plan["php_ini"] = memory
        plan["mysql"] = mysql
        for index, (uses, reason) in excluded.items():
            plan["steps"][index] = dict(kind="excluded", name=plan["steps"][index]["name"], uses=uses,reason=reason)
    return plans


# Assemble the distribution's own MySQL binary, loader and libraries. Mixing the
# Oracle Linux MySQL 5.7 binary with Debian OpenSSL changes its ABI.
MYSQL_COPY = """RUN mkdir -p /payload/lib /payload/bin && \
    cp /usr/sbin/mysqld /usr/bin/mysql /usr/bin/mysqladmin /usr/bin/mysql_tzinfo_to_sql /payload/bin/ && \
    for bin in /payload/bin/*; do ldd "$bin"; done >/tmp/ldd && \
    awk '/=> \\/|^[[:space:]]*\\// {for (i=1;i<=NF;i++) if ($i ~ /^\\//) print $i}' /tmp/ldd | sort -u >/tmp/libs && \
    while IFS= read -r lib; do cp -L "$lib" /payload/lib/; done </tmp/libs && \
    cp -L /lib64/ld-linux-x86-64.so.2 /payload/lib/ && cp -a /usr/share/mysql /payload/share && \
    cp -a /usr/lib64/mysql/plugin /payload/plugins"""


def mysql_layers(ref):
    return [f"FROM {ref} AS mysql_service", MYSQL_COPY]


def job_setup(job):
    if not job.get("mysql"):
        return []
    service = job["mysql"]
    return [
        'shm_kb=$(df -Pk /dev/shm 2>/dev/null | awk "NR==2 {print \\$4}" || echo 0)',
        'if [[ "${shm_kb:-0}" =~ ^[0-9]+$ ]] && (( shm_kb >= 2097152 )); then mysqlwork=$(mktemp -d -p /dev/shm); else mysqlwork=$(mktemp -d); fi',
        'mysql_opts=(--no-defaults --user="$(id -un)" --datadir="$mysqlwork/db" --secure-file-priv="$mysqlwork/files" --socket="$mysqlwork/mysql.sock" '
        '--plugin-dir=/opt/harbor-mysql/plugins --lc-messages-dir=/opt/harbor-mysql/share '
        '--pid-file="$mysqlwork/mysql.pid" --log-error="$mysqlwork/error.log")',
        'mysql_fast=(--innodb-flush-log-at-trx-commit=0 --sync-binlog=0 --skip-log-bin --innodb-doublewrite=0)',
        'mysql_loader=(/opt/harbor-mysql/lib/ld-linux-x86-64.so.2 --library-path /opt/harbor-mysql/lib)',
        'mysql_bin() { local cmd=$1; shift; "${mysql_loader[@]}" "/opt/harbor-mysql/bin/$cmd" "$@"; }',
        'mkdir "$mysqlwork/db" "$mysqlwork/files"',
        'mysql_bin mysqld "${mysql_opts[@]}" --initialize-insecure || { cat "$mysqlwork/error.log"; exit 1; }',
        '"${mysql_loader[@]}" /opt/harbor-mysql/bin/mysqld "${mysql_opts[@]}" "${mysql_fast[@]}" --bind-address=127.0.0.1 --port='+str(service["port"])+' &',
        'mysql_job=$!',
        """trap 'kill -TERM "$mysql_job" 2>/dev/null || true; wait "$mysql_job" 2>/dev/null || true; rm -rf -- "$mysqlwork" "$work"' EXIT""",
        'mysql_cli=(--no-defaults --protocol=TCP --host=127.0.0.1 --port='+str(service["port"])+' --user=root)',
        'ready=0',
        'for ((a=0; a<'+str(service["retries"])+'; a++)); do '
        'if mysql_bin mysqladmin "${mysql_cli[@]}" --connect-timeout='+str(service["timeout"])+' ping >/dev/null 2>&1; then ready=1; break; fi; '
        'sleep '+str(service["interval"])+'; done',
        '[[ $ready == 1 ]] || { cat "$mysqlwork/error.log"; exit 1; }',
        # The official image imports system timezone tables by default.
        'set -o pipefail',
        'mysql_bin mysql_tzinfo_to_sql /usr/share/zoneinfo 2>/dev/null | mysql_bin mysql "${mysql_cli[@]}" mysql',
        'mysql_bin mysql "${mysql_cli[@]}" -e '+shlex.quote("CREATE DATABASE IF NOT EXISTS `"+service["database"]+"`"),
    ]


def runtime_lines(job):
    if "php" not in job["tools"]:
        return []
    version = job["tools"]["php"]
    runtime = f"/opt/runtime/php-{version}"
    return [
            # On cgroup v2 the public PHP runner analogue gets a CPU quota without
            # a CPU affinity mask. GNU nproc otherwise launches one PHPUnit child
            # per host CPU even for a four-core task.
            'if [[ -r /sys/fs/cgroup/cpu.max ]]; then read -r quota period </sys/fs/cgroup/cpu.max; '
            'if [[ "$quota" =~ ^[0-9]+$ && "$period" =~ ^[1-9][0-9]*$ ]]; then '
            'export OMP_THREAD_LIMIT=${OMP_THREAD_LIMIT:-$(( (quota + period - 1) / period ))}; fi; fi',
            f'export PHP_INI_SCAN_DIR="{runtime}/etc/php/conf.d"',
            # Use a per-job settings directory without touching the shared runtime.
            'phpini=$(mktemp -d)', 'export PHP_INI_SCAN_DIR="$PHP_INI_SCAN_DIR:$phpini"',
            'printf "%s\\n" '+shlex.quote(job.get("php_ini") or "; workflow defaults")+' >"$phpini/job.ini"',
            'export HARBOR_STEP_OUTPUT="$phpini/outputs" COMPOSER_ALLOW_SUPERUSER=1 '
            'COMPOSER_CACHE_DIR=/opt/composer-cache COMPOSER_NO_INTERACTION=1']


def composer_preflight(command):
    return bool(re.fullmatch(r"composer install(?: (?:-q|--[a-z][a-z-]*))*", command))


def php_image_ref(version):
    """Prefer an official locally cached release satisfying the workflow's numeric constraint."""
    norm = "8.4" if version.startswith("8.5") else version
    images = subprocess.check_output(["docker","image","ls","php","--format","{{.Tag}}"],text=True)
    releases = []
    for tag in images.splitlines():
        label = re.fullmatch(r"(\d+\.\d+\.\d+)-cli-bookworm",tag)
        if label and (label[1] == norm or label[1].startswith(norm + ".")):
            releases.append((tuple(map(int,label[1].split("."))), tag))
    return "php:" + (max(releases)[1] if releases else norm+"-cli-bookworm")


APT_MIRROR = (
    "sed -i 's|http://deb.debian.org/debian-security|http://mirrors.aliyun.com/debian-security|g; "
    "s|http://deb.debian.org/debian|http://mirrors.aliyun.com/debian|g; "
    "s|https://deb.debian.org/debian-security|http://mirrors.aliyun.com/debian-security|g; "
    "s|https://deb.debian.org/debian|http://mirrors.aliyun.com/debian|g' "
    "/etc/apt/sources.list /etc/apt/sources.list.d/*.sources /etc/apt/sources.list.d/*.list 2>/dev/null || true"
)
APT_DIRECT = "env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u all_proxy -u ALL_PROXY "
EXTENSIONS = (
    "RUN " + APT_MIRROR + " && "
    + APT_DIRECT + "apt-get -o Acquire::Retries=5 update && "
    + APT_DIRECT + "apt-get install -y --no-install-recommends "
    "libicu-dev libzip-dev libpng-dev libjpeg62-turbo-dev libfreetype6-dev libpq-dev libldap2-dev unzip git "
    "&& docker-php-ext-configure gd --with-jpeg --with-freetype "
    "&& docker-php-ext-install -j5 intl bcmath gd zip pdo_mysql pdo_pgsql exif pcntl ldap "
    "&& rm -rf /var/lib/apt/lists/*"
)


def runtime_stages(name, version, php_ref):
    # This stage carries the full extension ABI and its php.ini for each matrix runtime.
    prefix = "/opt/runtime/php-" + version
    return [f"FROM {php_ref} AS {name}", EXTENSIONS,
            "COPY --from=composer_cli /usr/bin/composer /usr/local/bin/composer",
            f'RUN printf "extension_dir={prefix}/lib/php/extensions/%s\\n" "$(basename "$(php-config --extension-dir)")" '
            '>/usr/local/etc/php/conf.d/00-matrix-extensions.ini']


def supporting_stages(plan, base, log, pins):
    if not any("php" in j["tools"] for j in plan):
        return [], []
    pins["composer:2"] = base("composer:2",log)
    stages = [f'FROM {pins["composer:2"]} AS composer_cli']
    copies = []
    images = {j["mysql"]["image"] for j in plan if j.get("mysql")}
    if len(images) > 1:
        raise ValueError("different MySQL versions require separate service runtimes")
    if images:
        ref, = images
        pins[ref] = base(ref,log)
        stages.extend(mysql_layers(pins[ref]))
        copies.append("COPY --from=mysql_service /payload/ /opt/harbor-mysql/")
    return stages, copies


def seed_composer(context):
    """Use only the archive portion of a pre-existing Composer dist cache, never vendor or auth/config files."""
    import shutil
    dest = context / "composer-seed"
    dest.mkdir(exist_ok=True)
    cache = context.parents[1]/"dependencies/composer-cache/files"
    if cache.is_dir():
        for archive in cache.glob("*/*/*.zip"):
            if archive.is_symlink() or not archive.is_file():
                continue
            target = dest/archive.relative_to(cache)
            if not target.exists():
                target.parent.mkdir(parents=True,exist_ok=True)
                shutil.copyfile(archive, target)
    return "COPY composer-seed/ /opt/composer-cache/files/"
