# Benchmark inputs

Run the command for your benchmark from the checkout root after `uv sync --frozen`. Each script writes to `data/<benchmark>/`. Obtain access from the dataset owner where required. Keep task files and provider credentials outside version control.

## BiomniBench

```sh
uv run --frozen python scripts/data/biomnibench.py
```

Use a Hugging Face login authorized for [BiomniBench-DA](https://huggingface.co/datasets/phylobio/BiomniBench-DA). The script downloads only the 40 configured task directories at the pinned revision. Install task-specific Python or R dependencies in the solver environment before starting a run.

## Harvey LAB Firm Knowledge

```sh
uv run --frozen python scripts/data/harvey.py
```

The [40 selected tasks](../configs/harvey/tasks.csv) use a [pinned upstream revision](https://github.com/harveyai/harvey-labs/tree/1f5ec53c71016e34ce1cefac3eea570dbc932293/tasks/firm-knowledge). For [private pilot reuse on WSL2](harvey-glm.md), pass `--pilot-archive`. To avoid downloading the corpus, pass `--source` with an unpacked directory containing `dms/matters/` and `tasks/<id>/task.json`. Use a filesystem with hard links. The script copies the archive once, makes the copied documents read-only and links them into each task. Source files are unchanged. The public mapping uses the order of the private checks, including when original IDs have gaps.

## HealthBench Hard

```sh
uv run --frozen python scripts/data/healthbench.py
```

The default downloads the official Hard JSONL and selects the exact [50 source IDs](../configs/healthbench/tasks.csv). Pass `--source FILE` to use a local JSONL copy. Negative-point predicates remain penalties.

## PaperBench Code-Dev

```sh
uv run --frozen python scripts/data/paperbench.py all data/paperbench
```

The loader uses the pinned [PaperBench source](https://github.com/openai/paperbench) and validates the official 20-paper split, including paper assets. Keep each paper’s original task instructions, weighted code checks and native feedback. A submission contains `submission/README.md` and the proposed implementation.

## ResearchQA

```sh
uv run --frozen python scripts/data/researchqa.py
```

The loader selects [50 source IDs](../configs/researchqa/tasks.csv) from the pinned [ResearchQA](https://huggingface.co/datasets/realliyifei/ResearchQA) validation split. Pass `--source FILE` for a local JSON array. Each source criterion retains five coverage levels.

## Input layout

Each prepared task has `instruction.md`, `environment/data/` and `tests/rubric.txt`. Some loaders also write provenance and evaluator metadata under `tests/`. The solver receives the instruction and workspace data. Keep evaluation files outside that workspace.
