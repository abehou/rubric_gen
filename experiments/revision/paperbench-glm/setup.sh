#!/usr/bin/env bash
# Run inside WSL2 as a regular user. No study, API client or relay is started.
set -euo pipefail
umask 077
here=$(cd -- "$(dirname -- "$0")" && pwd -P)
root=${PAPERBENCH_HOME:-"$HOME/rubric-gen/paperbench"}
if [[ $(uname -s) != Linux || $EUID == 0 || $root != /* || $root == /mnt/* ]]; then
    echo "Use a regular Linux account and an absolute path on the Linux filesystem." >&2
    exit 1
fi
for tool in git uv curl tar xz; do
    command -v "$tool" >/dev/null || { echo "Missing dependency: $tool" >&2; exit 1; }
done
unset PYTHONPATH PYTHONHOME VIRTUAL_ENV UV_PROJECT_ENVIRONMENT
export PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
export MKL_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1 NUMEXPR_NUM_THREADS=1
mkdir -p "$root"
root=$(cd "$root" && pwd -P)
runtime="$root/runtime"
# The configuration branch ships an older implementation without ZCode.
revision=4b22a68f60f075fd552e297aa7fff1219bece43d
if [[ ! -e "$runtime" ]]; then
    temp=$(mktemp -d "$root/.runtime.XXXXXXXX")
    trap 'rm -rf -- "$temp"' EXIT
    git clone --filter=blob:none --sparse --single-branch --depth 1 \
        --branch codex/healthbench-researchqa https://github.com/abehou/rubric_gen.git "$temp/repo"
    git -C "$temp/repo" sparse-checkout set src config
    if ! git -C "$temp/repo" cat-file -e "$revision^{commit}" 2>/dev/null; then
        git -C "$temp/repo" fetch --depth 1 --no-tags origin "$revision"
    fi
    mkdir "$temp/code"
    git -C "$temp/repo" archive "$revision" src config/runtime.json pyproject.toml uv.lock README.md |
        tar -xf - -C "$temp/code"
    (
        cd "$temp/code"
        git apply "$here/rubricon.patch"
        cp "$here/paperbench_reconciliation.py" src/rubric_gen/submission_revision/
    )
    mv -T "$temp/code" "$runtime"
fi
cd "$runtime"
git apply --reverse --check "$here/rubricon.patch"
cmp "$here/paperbench_reconciliation.py" src/rubric_gen/submission_revision/paperbench_reconciliation.py
uv sync --frozen --python 3.12 --no-dev
export PATH="$runtime/.venv/bin:$PATH"
# Leave the upstream template untouched. Keep worker coordination private to the PC.
export RUBRIC_GEN_RUNTIME_CONFIG="$root/runtime.json"
"$runtime/.venv/bin/python" -B - <<'PY'
import json
import os
from pathlib import Path
from rubric_gen.runtime.process_environment import install_controlled_process_environment

install_controlled_process_environment()
target = Path(os.environ["RUBRIC_GEN_RUNTIME_CONFIG"])
if not target.exists():
    config = json.loads(Path("config/runtime.json").read_text())
    config["coordination_dir"] = str(target.parent / "coordination")
    with target.open("x") as stream:
        json.dump(config, stream, indent=2)
        stream.write("\n")
PY
"$runtime/.venv/bin/python" -B "$here/check_method.py"
"$runtime/.venv/bin/python" -B "$here/prepare.py" "$root"
bash "$here/build-zcode.sh" "$root"
if [[ -x /usr/bin/bwrap ]] && /usr/bin/bwrap --ro-bind / / -- /bin/true; then
    echo "Basic bubblewrap mount check passed."
else
    echo "Bubblewrap is unavailable. Resolve before any solver work. Do not disable isolation." >&2
    exit 1
fi
echo "Preparation finished. Review the private input status above. No experiment was launched."
