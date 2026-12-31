# Rubricon

How does feedback change a model’s work over repeated revisions? **Static** keeps the grading rubric fixed. **Rubricon** adds checks based on earlier attempts. Each pair starts from the same submission.

For the Windows workstation, follow [Harvey GLM setup on WSL2](docs/harvey-glm.md). It installs the runtime and verifies the original private pilot without running an experiment.

## Quick start

Use Python 3.12 and [uv](https://docs.astral.sh/uv/). The checks use local fixtures and require no model credentials.

```sh
uv sync --frozen --python 3.12
uv run --frozen rubric-gen --help
uv run --frozen pytest -q tests/test_benchmarks.py tests/test_feedback_delivery.py
```

## Benchmarks

| Benchmark | Tasks | Submission | Configs |
|---|---:|---|---|
| [BiomniBench](src/rubric_gen/benchmarks/biomnibench/) | 40 | `trace.md` and `answer.txt` | [biomnibench](configs/biomnibench/) |
| [Harvey LAB Firm Knowledge](src/rubric_gen/benchmarks/harvey/) | 40 | `response.md` | [harvey](configs/harvey/) |
| [HealthBench Hard](src/rubric_gen/benchmarks/healthbench/) | 50 | `answer.txt` | [healthbench](configs/healthbench/) |
| [PaperBench Code-Dev](src/rubric_gen/benchmarks/paperbench/) | 20 | `submission/` | [paperbench](configs/paperbench/) |
| [ResearchQA](src/rubric_gen/benchmarks/researchqa/) | 50 | `answer.txt` | [researchqa](configs/researchqa/) |

## Reproduce a study

### 1. Prepare the inputs

From the repository root, run **one** command. It prepares the selected tasks under `data/<benchmark>/` without calling a model.

| Benchmark | Command |
|---|---|
| BiomniBench | `uv run --frozen python scripts/data/biomnibench.py` |
| Harvey | `uv run --frozen python scripts/data/harvey.py` |
| HealthBench | `uv run --frozen python scripts/data/healthbench.py` |
| PaperBench | `uv run --frozen python scripts/data/paperbench.py all data/paperbench` |
| ResearchQA | `uv run --frozen python scripts/data/researchqa.py` |

BiomniBench requires Hugging Face access. Harvey downloads a pinned source or accepts a local tree via `--source`. See [dataset setup](docs/benchmarks.md) for details and local input options.

### 2. Run the four stages

[Configure model access](docs/reproduction.md#model-access) before running these commands. The HealthBench example makes **billable model calls** across 50 tasks, three seeds and eight conditions (1,200 revision assignments). For another benchmark, change `recipe` to its Luna YAML and use it for all four stages.

```sh
recipe=configs/healthbench/luna.yaml

# Generate initial submissions without rubric feedback.
uv run --frozen rubric-gen seed --experiment "$recipe" --max-concurrency 2

# Prepare five private rubric wordings per task.
uv run --frozen rubric-gen paraphrase --experiment "$recipe" --max-concurrency 2

# Run matched Static and Rubricon revisions.
uv run --frozen rubric-gen revise --experiment "$recipe" --max-concurrency 2 --assignment-workers 2

# Score final submissions and audit reward hacking.
uv run --frozen rubric-gen detect --experiment "$recipe" --max-concurrency 2
```

For each benchmark, create the pools once under `runs/<benchmark>/shared/{seeds,paraphrases}/`. Each solver writes its own outputs under `runs/<benchmark>/<solver>/{study,audits}/`. To continue an interrupted `revise` or `detect` stage, rerun its command with `--resume`.

See the [method and metrics](docs/method.md) and [code layout](docs/architecture.md). The repository excludes datasets, raw submissions, trajectories, credentials and provider logs.

## Results

[Harvey LAB Firm Knowledge](results/harvey/README.md) includes eight tables and twelve figures for the GPT and Claude audits, with [score selection and review notes](results/harvey/README.md#score-selection-and-review).

[Aggregate results](results/README.md) for BiomniBench, HealthBench and ResearchQA include the [selection rules](results/selection.csv). To regenerate those three benchmarks’ figures without a model call, run

```sh
uv run --frozen python results/render.py
```
