#!/usr/bin/env bash
# Both verification jobs use the same Linux x64 release. Avoid a per-run
# release API lookup and check the published digest before running any tool.
set -euo pipefail
: "${RUNNER_TEMP:?}" "${GITHUB_PATH:?}"
archive="$RUNNER_TEMP/oss-cad-suite.tgz"
url=https://github.com/YosysHQ/oss-cad-suite-build/releases/download/2026-05-15/oss-cad-suite-linux-x64-20260515.tgz
digest=fbfb8dfb6ab9b4cba7a1b5415e30c14d61535f21d5d3c1627a1d58ee611356ab
curl --fail --location --silent --show-error --retry 4 --retry-all-errors \
    --connect-timeout 20 --max-time 240 --retry-max-time 480 --output "$archive" "$url"
printf '%s  %s\n' "$digest" "$archive" | sha256sum -c -
tar -xzf "$archive" -C "$RUNNER_TEMP"
mkdir -p .tools
ln -s "$RUNNER_TEMP/oss-cad-suite" .tools/oss-cad-suite
echo "$RUNNER_TEMP/oss-cad-suite/bin" >> "$GITHUB_PATH"
.tools/oss-cad-suite/bin/verilator --version
.tools/oss-cad-suite/bin/yosys -V
