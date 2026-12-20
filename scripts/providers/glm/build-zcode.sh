#!/usr/bin/env bash
# Build the same CLI release as the GLM Static setup in a private Linux directory.
set -euo pipefail
umask 077
root=${1:?absolute dependencies directory required}
target="$root/zcode"
revision=a4b4445141eb7d3b3e99eada9292775383bfc44e
if [[ $(uname -sm) != "Linux x86_64" || $EUID == 0 || $root != /* ]]; then
    echo "Use an unprivileged x86-64 Linux environment." >&2
    exit 1
fi
mkdir -p "$root"
if [[ ! -e "$target" ]]; then
    temp=$(mktemp -d "$root/.zcode.XXXXXXXX")
    trap 'rm -rf -- "$temp"' EXIT
    cd "$temp"
    mkdir -p dist/{node,bin,provider} tools
    node=node-v24.14.0-linux-x64.tar.xz
    url=https://nodejs.org/dist/v24.14.0
    curl -fLsS --retry 3 "$url/$node" -o "$node"
    curl -fLsS --retry 3 "$url/SHASUMS256.txt" | grep -F "  $node" | sha256sum -c -
    tar -xJf "$node" --strip-components=1 -C dist/node
    export PATH="$temp/tools:$temp/dist/node/bin:$PATH"
    export COREPACK_HOME="$temp/corepack" PNPM_HOME="$temp/pnpm" npm_config_cache="$temp/npm"
    corepack enable --install-directory "$temp/tools"
    corepack prepare pnpm@10.33.2 --activate
    curl -fLsS --retry 3 "https://codeload.github.com/zai-org/ZCode/tar.gz/$revision" -o source.tar.gz
    mkdir source
    tar -xzf source.tar.gz --strip-components=1 -C source
    cd source
    node -e 'if (require("./apps/zcode-cli/package.json").version !== "0.18.0") process.exit(1)'
    pnpm install --frozen-lockfile --store-dir "$temp/store"
    pnpm --filter @zcode/cli... build
    output=apps/zcode-cli/packages/cli/dist
    install -m 0644 "$output/zcode.cjs" "$temp/dist/zcode.cjs"
    install -m 0644 "$output/provider/zcode-builtin.json" "$temp/dist/provider/"
    cat > "$temp/dist/bin/zcode" <<'WRAPPER'
#!/bin/sh
runtime=$(cd "$(dirname "$0")/.." && pwd -P)
exec "$runtime/node/bin/node" "$runtime/zcode.cjs" "$@"
WRAPPER
    chmod 0700 "$temp/dist/bin/zcode"
    mv -T "$temp/dist" "$target"
fi
test -x "$target/bin/zcode"
test -s "$target/provider/zcode-builtin.json"
"$target/node/bin/node" --check "$target/zcode.cjs"
echo "ZCode CLI files present, JavaScript syntax checked. No agent session started."
