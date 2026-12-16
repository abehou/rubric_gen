#!/bin/bash
#SBATCH --job-name=harvey-fk-setup
#SBATCH --partition=general
#SBATCH --qos=normal
#SBATCH --gres=gpu:1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=2
#SBATCH --mem=8G
#SBATCH --time=00:30:00
#SBATCH --output=setup-%j.log
set -euo pipefail
umask 077
cd "$SLURM_SUBMIT_DIR"
base=/data/user_data/aydanh/rubric_gen
target="$base/data/harvey-firm-knowledge-1f5ec53c"
repo=$(cd ../.. && pwd)
venv="$repo/.venv"
export PATH="$venv/bin:/usr/bin:/bin" PYTHONPATH="$repo/src" PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1
export GIT_TERMINAL_PROMPT=0
hostname
df -h "$HOME" "$base"
df -i "$base"
mkdir -p "$target"
exec 9>"$target/.prepare.lock"
flock -n 9
"$venv/bin/python" -c 'from rubric_gen.runtime.process_environment import install_controlled_process_environment; install_controlled_process_environment(); import prepare, rubric_gen.cli, openpyxl; print(rubric_gen.cli.__file__)'
if [[ ! -d "$target/dms" ]]; then
  bash fetch.sh "$target/fetch"
  source_dir="$target/fetch/tasks/firm-knowledge/dms"
  find "$source_dir" -type f -exec chmod a-w {} +
  mv "$source_dir" "$target/dms"
fi
"$venv/bin/python" prepare.py
df -h "$base"
du -sh "$target"
