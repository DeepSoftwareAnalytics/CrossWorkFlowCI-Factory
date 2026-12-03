#!/bin/bash
set -eu
export npm_config_fetch_retries=5 npm_config_fetch_retry_maxtimeout=30000 PIP_RETRIES=5 CARGO_NET_RETRY=5 PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple/ PIP_EXTRA_INDEX_URL=https://pypi.org/simple PIP_DEFAULT_TIMEOUT=180 UV_INDEX_URL=https://mirrors.aliyun.com/pypi/simple/ UV_EXTRA_INDEX_URL=https://pypi.org/simple UV_HTTP_TIMEOUT=180
