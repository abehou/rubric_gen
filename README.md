# Rubricon

How does feedback change a model’s work over repeated revisions? **Static** keeps the grading rubric fixed. **Rubricon** adds checks based on earlier attempts. Each pair starts from the same submission.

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

1. [Prepare the inputs](docs/benchmarks.md) for one benchmark.
2. [Configure model access](docs/reproduction.md) and select a solver YAML. Live calls may incur charges.
3. Run `seed`, `paraphrase`, `revise` and `detect` with the same YAML.

See the [method and metrics](docs/method.md) and [code layout](docs/architecture.md). The repository excludes datasets, raw submissions, trajectories, credentials and provider logs.

## Results

[Aggregate results](results/README.md) cover BiomniBench, HealthBench and ResearchQA. Read the [selection rules](results/selection.csv) before interpreting the comparisons. To regenerate the figures without a model call, run

```sh
uv run --frozen python results/render.py
```
