#!/usr/bin/env bash
#SBATCH --job-name=rubric-revise
#SBATCH --partition=general
#SBATCH --qos=normal
#SBATCH --gres=gpu:1
#SBATCH --cpus-per-task=4
#SBATCH --mem=16G
#SBATCH --time=02:00:00
#SBATCH --output=/data/user_data/%u/rubric_gen/runs/%x-%j.log

# Submit from the checkout after preparing data, seeds and paraphrases.
set -euo pipefail
umask 077
cd "${SLURM_SUBMIT_DIR:?}"
root="/data/user_data/${USER:?}/rubric_gen"
case "${1:-}" in
    biomnibench|harvey|healthbench|paperbench|researchqa) benchmark=$1 ;;
    *) echo "Specify a benchmark directory." >&2; exit 2 ;;
esac
case "${2:-}" in
    luna|haiku|glm|deepseek) solver=$2 ;;
    *) echo "Specify a solver recipe." >&2; exit 2 ;;
esac
recipe="configs/$benchmark/$solver.yaml"
cmp "$recipe" "$root/$recipe"
export VIRTUAL_ENV="${VIRTUAL_ENV:-$root/cache/venvs/rubric-gen}"
export PATH="$VIRTUAL_ENV/bin:$PATH" PYTHONPATH="$PWD/src"
export PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1 RUBRIC_GEN_PROJECT_ROOT="$root"
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1 NUMEXPR_NUM_THREADS=1
export XDG_CACHE_HOME="$root/cache" TMPDIR="$root/runs/tmp/${SLURM_JOB_ID:?}"
mkdir -p "$TMPDIR"
command=("$VIRTUAL_ENV/bin/rubric-gen")
if [[ "$solver" == deepseek ]]; then
    command=("$VIRTUAL_ENV/bin/python" scripts/providers/deepseek.py)
fi
exec "${command[@]}" revise --experiment "$root/$recipe" \
    --max-concurrency "${REQUEST_WORKERS:?}" --assignment-workers "${ASSIGNMENT_WORKERS:?}"
