FROM golang@sha256:d4287285014a0f2664e06158c254c19ac707abbdc2120e66cf6a5b6b6d29ed8f AS rt_go
FROM rust@sha256:75d26c23c24cc6ea1cdabf0714a6bff8fd7bf3248716043fd7ae86dac7f41b94 AS rt_rust
FROM docker.1ms.run/library/node@sha256:a9d1a8d55c021ed343f07bf360b214da01a663c00e1ea1ab925e64b296611a31 AS rt_node
FROM ghcr.io/astral-sh/uv@sha256:a3ea1357342c1a4bf9a0c53a3deb1b55379aefa037338d8113d5771efa01774f AS helper_uv
FROM golangci/golangci-lint@sha256:fbfcfd12a6f8d7f1b97b3362ca80fc2a244d46863148c73cb88e7793af96c481 AS helper_gl
FROM ubuntu@sha256:168a88cc61bdd95c8f871e3903d4e0a525e340c2b28a70dadd6d1503ecc7c391 AS toolchains
ENV DEBIAN_FRONTEND=noninteractive
WORKDIR /app
RUN sed -i 's|http://archive.ubuntu.com/ubuntu|http://mirrors.aliyun.com/ubuntu|g; s|http://security.ubuntu.com/ubuntu|http://mirrors.aliyun.com/ubuntu|g; s|http://mirrors.aliyun.com/ubuntu|http://mirrors.aliyun.com/ubuntu|g' /etc/apt/sources.list.d/ubuntu.sources /etc/apt/sources.list 2>/dev/null || true && env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u all_proxy -u ALL_PROXY apt-get -o Acquire::Retries=5 update && env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u all_proxy -u ALL_PROXY apt-get install -y --no-install-recommends build-essential ca-certificates curl git iproute2 jq libssl-dev make nano pipx pkg-config procps python3 python3-dev python3-pip python3-venv unzip zip zsh && rm -rf /var/lib/apt/lists/*
RUN env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u all_proxy -u ALL_PROXY apt-get -o Acquire::Retries=5 update && VALID_EXTRA=''; for p in clang file libprotobuf-dev libpython3-dev locales lsof protobuf-compiler psmisc ripgrep rsync; do LC_ALL=C apt-cache policy "$p" | grep -Eq '^[[:space:]]*Candidate: [0-9]' && VALID_EXTRA="$VALID_EXTRA $p"; done; ([ -z "$VALID_EXTRA" ] || env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u all_proxy -u ALL_PROXY apt-get install -y --no-install-recommends $VALID_EXTRA) && rm -rf /var/lib/apt/lists/*
COPY --from=rt_go /usr/local/go/ /usr/local/go/
COPY --from=rt_rust /usr/local/cargo/ /usr/local/cargo/
COPY --from=rt_rust /usr/local/rustup/ /usr/local/rustup/
COPY --from=rt_node /usr/local/bin/node /usr/local/bin/node
COPY --from=rt_node /usr/local/lib/node_modules /usr/local/lib/node_modules
COPY --from=helper_uv /uv /uvx /usr/local/bin/
COPY --from=helper_gl /usr/bin/golangci-lint /usr/local/bin/golangci-lint
RUN mkdir -p /go/pkg/mod /go/bin /opt/go-build-cache /opt/cargo-target /opt/npm-cache/yarn /opt/npm-cache/pnpm-store /opt/npm-cache/bun /opt/eco-cache/corepack /opt/eco-cache/uv /opt/eco-cache/uv-python /opt/wheels /opt/pip-cache /root/.cargo /root/.m2 /root/.gradle /root/.npm /opt/composer-cache
RUN ln -sf /usr/local/lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm && ln -sf /usr/local/lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx && ln -sf /usr/local/lib/node_modules/corepack/dist/corepack.js /usr/local/bin/corepack 2>/dev/null && (COREPACK_HOME=/opt/eco-cache/corepack corepack enable >/dev/null 2>&1 || true) || true
RUN ([ -e /usr/local/bin/python ] || ln -sf /usr/bin/python3 /usr/local/bin/python)
RUN install -d -m 1777 /ci-scratch
RUN ln -sfn /go /root/go && ([ -x /usr/local/bin/golangci-lint ] && ln -sf /usr/local/bin/golangci-lint /go/bin/golangci-lint || true)
RUN git config --system --add safe.directory '*' && rm -f /usr/lib/python*/EXTERNALLY-MANAGED /usr/local/lib/python*/EXTERNALLY-MANAGED
ENV PATH="/opt/venv/bin:/go/bin:/usr/local/go/bin:/usr/local/cargo/bin:/root/.cargo/bin:/root/.local/bin:/usr/local/bin:/usr/bin:/bin:$PATH"
ENV LANG=C.UTF-8
ENV LC_ALL=C.UTF-8
ENV GIT_DISCOVERY_ACROSS_FILESYSTEM=1
ENV GOPATH=/go
ENV GOMODCACHE=/go/pkg/mod
ENV GOCACHE=/opt/go-build-cache
ENV GOMAXPROCS=8
ENV GOPROXY=file:///go/pkg/mod/cache/download
ENV GOSUMDB=off
ENV GOTOOLCHAIN=local
ENV CARGO_HOME=/root/.cargo
ENV CARGO_NET_OFFLINE=true
ENV CARGO_BUILD_JOBS=12
ENV RUST_TEST_THREADS=4
ENV CWCI_MAX_NODE_CPUS=8
ENV PYTEST_XDIST_AUTO_NUM_WORKERS=4
ENV NPM_CONFIG_CACHE=/opt/npm-cache
ENV NPM_CONFIG_OFFLINE=true
ENV NPM_CONFIG_REGISTRY=https://registry.npmjs.org
ENV npm_config_registry=https://registry.npmjs.org
ENV npm_config_prefer_offline=true
ENV COREPACK_HOME=/opt/eco-cache/corepack
ENV YARN_CACHE_FOLDER=/opt/npm-cache/yarn
ENV YARN_GLOBAL_FOLDER=/opt/npm-cache/yarn
ENV YARN_ENABLE_GLOBAL_CACHE=true
ENV YARN_ENABLE_NETWORK=false
ENV BUN_INSTALL_CACHE_DIR=/opt/npm-cache/bun
ENV RUSTUP_PERMIT_COPY_RENAME=1
ENV TIKTOKEN_CACHE_DIR=/opt/eco-cache/tiktoken
ENV DATA_GYM_CACHE_DIR=/opt/eco-cache/tiktoken
ENV PNPM_STORE_DIR=/opt/npm-cache/pnpm-store
ENV npm_config_store_dir=/opt/npm-cache/pnpm-store
ENV npm_config_cache=/opt/npm-cache
ENV npm_config_manage_package_manager_versions=false
ENV PNPM_MANAGE_PACKAGE_MANAGER_VERSIONS=false
ENV npm_config_engine_strict=false
ENV COREPACK_ENABLE_STRICT=0
ENV PIP_CACHE_DIR=/opt/pip-cache
ENV PIP_BREAK_SYSTEM_PACKAGES=1
ENV UV_BREAK_SYSTEM_PACKAGES=1
ENV UV_CACHE_DIR=/opt/eco-cache/uv
ENV UV_PYTHON_INSTALL_DIR=/opt/eco-cache/uv-python
ENV PIP_FIND_LINKS=/opt/wheels
ENV UV_FIND_LINKS=/opt/wheels
ENV COMPOSER_CACHE_DIR=/opt/composer-cache
ENV GRADLE_USER_HOME=/root/.gradle
ENV RUSTUP_HOME=/usr/local/rustup
ENV CARGO_PROFILE_DEV_DEBUG=0
ENV CARGO_PROFILE_TEST_DEBUG=0
ENV VIRTUAL_ENV=/opt/venv
ENV UV_PYTHON=3.13
FROM toolchains AS warm
ARG CWCI_GHA_PRECOMPILE_DEPS=0
ENV CWCI_GHA_PRECOMPILE_DEPS=${CWCI_GHA_PRECOMPILE_DEPS}
ENV CARGO_NET_OFFLINE=false NPM_CONFIG_OFFLINE=false YARN_ENABLE_NETWORK=true UV_OFFLINE=0 PIP_NO_INDEX=0 GOTOOLCHAIN=auto
ENV GOPROXY=https://goproxy.cn,https://proxy.golang.org,direct
ADD repair.tar /tmp/warm-right/
ADD fault.tar /tmp/warm-wrong/
COPY warm-gha.sh /tmp/warm-gha.sh
RUN set -u; (cd /tmp/warm-right && timeout 720 bash /tmp/warm-gha.sh) || true; _lc=0; for _lf in $(cd /tmp/warm-wrong && find . -maxdepth 4 \( -name Cargo.lock -o -name go.sum -o -name go.mod -o -name package-lock.json -o -name pnpm-lock.yaml -o -name yarn.lock -o -name uv.lock -o -name pyproject.toml -o -name .python-version -o -name 'requirements*.txt' -o -name composer.lock -o -name pom.xml \) -not -path '*/node_modules/*' 2>/dev/null); do if ! cmp -s "/tmp/warm-wrong/$_lf" "/tmp/warm-right/$_lf" 2>/dev/null; then _lc=1; break; fi; done; if [ "$_lc" = "1" ]; then (cd /tmp/warm-wrong && CWCI_WARM_DELTA=1 timeout 240 bash /tmp/warm-gha.sh) || true; fi
COPY pre-seal.sh /tmp/pre-seal.sh
RUN bash /tmp/pre-seal.sh 1 'npm pnpm uv cargo go' /tmp/warm-right /tmp/warm-wrong
FROM toolchains
COPY --from=warm /opt/eco-cache/ /opt/eco-cache/
COPY --from=warm /go/pkg/mod/ /go/pkg/mod/
COPY --from=warm /opt/go-build-cache/ /opt/go-build-cache/
COPY --from=warm /opt/npm-cache/ /opt/npm-cache/
RUN rm -rf /root/.npm && ln -sfn /opt/npm-cache /root/.npm
RUN ([ ! -x /opt/eco-cache/pnpm/pnpm ] || ln -sfn /opt/eco-cache/pnpm/pnpm /usr/local/bin/pnpm) && ([ ! -x /opt/eco-cache/bun/bun ] || ln -sfn /opt/eco-cache/bun/bun /usr/local/bin/bun)
COPY --from=warm /opt/wheels/ /opt/wheels/
COPY --from=warm /opt/pip-cache/ /opt/pip-cache/
COPY --from=warm /opt/venv/ /opt/venv/
RUN ls -d /opt/eco-cache/uv-python/*/lib 2>/dev/null > /etc/ld.so.conf.d/cwci-python.conf || true; for _lpy in /opt/eco-cache/uv-python/*/lib/libpython3.*.so*; do [ -e "$_lpy" ] && ln -sf "$_lpy" /usr/local/lib/ 2>/dev/null || true; done; ldconfig 2>/dev/null || true
COPY --from=warm /root/.cargo/ /root/.cargo/
COPY --from=warm /usr/local/rustup/ /usr/local/rustup/
COPY --from=warm /opt/cargo-target/ /opt/cargo-target/
COPY cgroup-nproc /usr/local/bin/nproc
COPY harbor-sudo /opt/harbor-sudo
RUN chmod 755 /usr/local/bin/nproc /opt/harbor-sudo && ([ -x /usr/bin/sudo ] || ln -sf /opt/harbor-sudo /usr/local/bin/sudo)
ADD fault.tar /app/
RUN cd /app && rm -rf .git && find . -xtype l -delete 2>/dev/null || true && git init -q --template= . && git symbolic-ref HEAD refs/heads/main && git -c core.hooksPath=/dev/null add -f -A && git -c core.hooksPath=/dev/null -c commit.gpgSign=false -c user.name=Baseline -c user.email=baseline@localhost commit -qm baseline --allow-empty
