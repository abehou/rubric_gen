#!/usr/bin/env bash
# Prepare the shared Linux runtime. This script never starts a relay or an agent.
set -euo pipefail
umask 077
cd "$(dirname "$0")/../../.."
if [[ "$(uname -sm)" != "Linux x86_64" || $EUID == 0 || "$PWD" == /mnt/* ]]; then
    echo "Use an unprivileged account in the Linux filesystem on x86-64 Linux or WSL2." >&2
    exit 1
fi
for dependency in git uv curl tar xz sha256sum make g++ bwrap; do
    command -v "$dependency" >/dev/null || { echo "Missing $dependency" >&2; exit 1; }
done
export PYTHONNOUSERSITE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
export NUMEXPR_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1
uv sync --frozen --python 3.12
bash scripts/providers/glm/build-zcode.sh "$PWD/dependencies"
/usr/bin/bwrap --ro-bind /usr /usr --ro-bind /lib /lib --ro-bind /lib64 /lib64 \
    --proc /proc --dev /dev --tmpfs /tmp -- /usr/bin/true
uv run --frozen python -m pytest -q tests/test_benchmarks.py tests/test_feedback_delivery.py tests/test_reconciliation.py
echo "Runtime and provider-free tests complete. No study or relay started."
