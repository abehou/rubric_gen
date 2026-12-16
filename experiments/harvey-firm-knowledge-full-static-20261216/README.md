# Harvey LAB · Law Firm Knowledge

[Task 121 and its full rubric](example-121.md) · [Experiment](pilot.yaml) · [Official source](https://github.com/harveyai/harvey-labs/tree/1f5ec53c71016e34ce1cefac3eea570dbc932293/tasks/firm-knowledge)

Five tasks × three replicates produce 15 GPT-6 Luna Low trajectories. Each agent searches a private workspace copy of the shared firm archive and submits `response.md`. The original task JSON and scoring rules stay outside that workspace.

| Task | Subject | Criteria |
|---|---|---:|
| 011 | EBITDA add-backs | 19 |
| 021 | Secured credit facilities | 24 |
| 041 | Lead underwriters | 23 |
| 121 | Settlement amounts | 18 |
| 141 | Fraud carve-outs | 29 |

Full Static uses equal binary items scaled to 100. The solver receives scores, reasons and the selected rubric after the initial answer. The native seed pool records a primary solution and a separate elicitation attempt for each replicate. Five wording variants per task use index 0 for revision, 1 for development and 2–4 for held-out evaluation. An unchanged solution tree ends revision from turn 5 onward. Turn 10 is the limit.

## Mac

From the repository root, with a synchronized project virtual environment:

```bash
p=experiments/harvey-firm-knowledge-full-static-20261216
run="$PWD/runs/harvey-firm-knowledge-mac-20261216"
export PATH="$PWD/.venv/bin:$PATH" PYTHONPATH="$PWD/src" PYTHONNOUSERSITE=1
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1
bash "$p/fetch.sh" "$run/source"
.venv/bin/python "$p/local_setup.py" "$run"
```

The next command costs money. Supply a separately funded `HARVEY_OPENAI_API_KEY` in the environment and set `PILOT_USD_CAP` to the approved limit. The same directory and cap reuse the ledger and completed seed, paraphrase and revision checkpoints.

```bash
.venv/bin/python "$p/run_local.py" "$run" --cap "$PILOT_USD_CAP" --workers 4
```

The owner runs seed generation, paraphrasing and Full Static revision. It does not run outcome audits.

## Babel

In a checkout of this branch with the project environment installed, submit preparation from this directory.

```bash
cd experiments/harvey-firm-knowledge-full-static-20261216
sbatch setup.sbatch
```

The setup job checks space, fetches only the shared document subtree and validates all five inputs on a compute node. The template uses the project's DATA root. For a new study, use the native `seed`, `paraphrase` and `revise` commands with `pilot.yaml`.

To continue a Mac study, transfer its private output directory separately after workers stop. Retain the Mac-generated YAML and use `RUBRIC_GEN_PATH_MAP_FILE` to map the Mac input directory to the prepared DATA inputs and the Mac run directory to its copied outputs. Validate the transferred study before resuming. Active solver sessions are machine-local. Git contains no pilot credentials, raw DMS files or run outputs.
