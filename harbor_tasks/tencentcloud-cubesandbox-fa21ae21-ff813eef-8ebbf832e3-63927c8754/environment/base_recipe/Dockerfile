FROM node@sha256:7c400d78797d8cbe3f6bb21d2227b86af4cd24b0014cc9f62ff989cc16de988e AS runtime0
FROM runtime0 AS toolchains
COPY --from=runtime0 /usr/local/ /opt/runtime/node-22/
WORKDIR /app
RUN mkdir -p /opt/frozen-go /opt/wheels /opt/go-mod /opt/npm-cache /opt/eco-cache /root/.m2 /root/.npm
RUN node_home=/opt/runtime/node-22 && node_version=$("$node_home/bin/node" -p process.versions.node) && cache="${XDG_CACHE_HOME:-$HOME/.cache}/node-gyp/$node_version" && test -f "$node_home/include/node/node.h" && mkdir -p "$cache" && ln -sfnT "$node_home/include" "$cache/include" && "$node_home/bin/node" -e 'const v=require(process.argv[1]).installVersion; if(!Number.isInteger(v))process.exit(1); console.log(v)' "$node_home/lib/node_modules/npm/node_modules/node-gyp/package.json" > "$cache/installVersion"
FROM toolchains AS warm
ADD fault.tar /build-wrong/
COPY warm-wrong.sh /tmp/warm-wrong.sh
RUN cd /build-wrong && bash /tmp/warm-wrong.sh
FROM toolchains
COPY --from=warm /opt/frozen-go/ /opt/frozen-go/
COPY --from=warm /opt/wheels/ /opt/wheels/
COPY --from=warm /opt/go-mod/ /opt/go-mod/
COPY --from=warm /opt/npm-cache/ /opt/npm-cache/
COPY --from=warm /opt/eco-cache/ /opt/eco-cache/
COPY --from=warm /root/.m2/ /root/.m2/
COPY cgroup-nproc /usr/local/bin/nproc
COPY harbor-cgroup-cpus.cjs /opt/harbor-cgroup-cpus.cjs
RUN chmod 755 /usr/local/bin/nproc && chmod 644 /opt/harbor-cgroup-cpus.cjs
ADD fault.tar /app/
COPY dependency-preflight.sh /opt/dependency-preflight.sh
