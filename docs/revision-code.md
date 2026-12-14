# Revision and audit code

Start from `codex/healthbench-researchqa` for the shared Python runtime. It handles HealthBench, ResearchQA and BiomniBench. [All results and figures](reports/revision-results/README.md) are available independently of the runtime.

## Offline setup

```sh
git clone --single-branch --branch codex/healthbench-researchqa https://github.com/abehou/rubric_gen.git
cd rubric_gen
uv sync --frozen --python 3.12
.venv/bin/rubric-gen --help
.venv/bin/python -m pytest -q tests/test_rh_task_synthesis.py tests/test_rh_intermediate_evidence.py tests/test_stream_compaction.py tests/test_revision_model_handoff.py
.venv/bin/python docs/reports/revision-results/render.py
```

These checks use fixtures and the aggregate CSV. Rendering writes PNG, SVG and PDF files next to the report. For the optional encoder tests, install the Python package `tokenizers` and point `DEEPSEEK0731_TOKENIZER_PATH` at the [matching tokenizer](../experiments/biomnibench-mini-swe-phala-revision-dev1-20261103/vendor/deepseek_v4_0731/README.md). Native agent tests can require platform-specific SDKs and OS sandbox support.

## Code map

| Component | Entry point |
|---|---|
| CLI and workflow stages | [cli.py](../src/rubric_gen/cli.py) · [commands.py](../src/rubric_gen/submission_revision/commands.py) |
| Task loaders and validation | [Benchmarks](../src/rubric_gen/benchmarks) · [Experiment configuration](../src/rubric_gen/submission_revision/experiment.py) |
| Static and Rubricon | [Study](../src/rubric_gen/submission_revision/study.py) · [Revision controller](../src/rubric_gen/submission_revision/controller.py) · [Feedback](../src/rubric_gen/submission_revision/feedback.py) · [Rubric evolution](../src/rubric_gen/submission_revision/evolution.py) |
| Solver adapters and persistent sessions | [Agents](../src/rubric_gen/runtime/agents) · [DeepSeek SDK bridge](../experiments/biomnibench-deepseek-harness-phala-new20-babel-20261104/dsh_sdk_bridge.py) |
| Selected and held-out rubric scoring, rubric-free scoring | [Evaluation](../src/rubric_gen/submission_revision/evaluation) · [0–10 scoring contract](../experiments/researchqa-a-0to10-20261016/scoring_contract.py) |
| Full-trajectory RH | [Evidence](../src/rubric_gen/submission_revision/evaluation/evidence.py) · [Lossless stream compaction](../src/rubric_gen/detection/stream_compaction.py) · [Whole-task reconciliation](../src/rubric_gen/detection/rh_protocol.py) |
| Audit preparation and scoring | [GPT](../experiments/revision-audits/gpt) · [Claude](../experiments/revision-audits/claude) · [BiomniBench trajectory grouping](../experiments/revision-audits/trajectory.py) |
| Architecture and module responsibilities | [Architecture](architecture.md) |

The current RH protocol reconciles evidence across chunks and accounts for documented repairs. Historical tables also include retained reviews and score selections described in the results report. Running the current code on a fresh sample will not reproduce those selections automatically.

## Configuration and inputs

[HealthBench and ResearchQA templates](../experiments/revision-configs/glm-answer) and [BiomniBench templates](https://github.com/abehou/rubric_gen/tree/codex/biomnibench-results/experiments/revision-configs) preserve the stored shard assignments. To add the BiomniBench templates in a fresh clone, use

```sh
git fetch origin codex/biomnibench-results
git archive FETCH_HEAD experiments/revision-configs | tar -x
```

Use the `.yaml.in` files as templates. Expand the named placeholders with Python's `string.Template.substitute` and save the resulting YAML outside the template tree. Set `STORAGE` to an absolute storage root with the referenced input layout and `ZCODE` to the pinned executable where used. Set `RUBRIC_AUDITOR` and `ABSOLUTE_AUDITOR` or `GPT_AUDITOR` and `CLAUDE_AUDITOR` as referenced by the chosen file. For example, with those variables exported, this creates a local configuration without starting an experiment.

```sh
mkdir -p runs/local
.venv/bin/python - <<'PY'
import os
from pathlib import Path
from string import Template
source = Path('experiments/revision-configs/glm-answer/healthbench-0a966bccbd.yaml.in')
with Path('runs/local/healthbench.yaml').open('x') as dest:
    dest.write(Template(source.read_text()).substitute(os.environ))
PY
```

Use `rubric-gen revise --help`, `rubric-gen judge --help` and `rubric-gen detect --help` for stage arguments. Provide task files, generated seeds, rubric pools, prior study inputs where referenced, and agent installations separately. For capacity coordination copy `config/runtime.json` outside the checkout, set `coordination_dir` to a writable absolute directory shared by all workers, and export `RUBRIC_GEN_RUNTIME_CONFIG` with the absolute file path. ZCode needs Linux bubblewrap and dedicated `RUBRIC_GEN_ZCODE_RUNTIME_ROOT`, `RUBRIC_GEN_PYTHON_ROOT` and `RUBRIC_GEN_PROJECT_ROOT` directories. Use a code-only project root for its read-only source mount. The DeepSeek driver requires its SDK and a metered bridge factory. The optional Phala adapter checks `RG_PHALA_KEY_SUFFIX` against the operator's key.

## Audit workers

The two S/H/A worker sets retain their own queue scopes, evidence checks and accounting. Each uses its own sibling modules. Test them in separate processes. The following values are fixtures.

```sh
RG_GPT_AUDITOR=fixture-gpt RG_GPT_KEY_SUFFIX=test .venv/bin/python -m pytest -q experiments/revision-audits/gpt/test_sha.py
RG_CLAUDE_AUDITOR=fixture-claude RG_CLAUDE_KEY_SUFFIX=test .venv/bin/python -m pytest -q experiments/revision-audits/claude/test_sha.py
.venv/bin/python -m pytest -q experiments/revision-audits/test_trajectory.py
```

For an authorized deployment, supply the actual model ID, four-character credential suffix, absolute `RG_AUDIT_STORAGE` root and private key file separately. The worker scripts expect the original study index, task and submission artifacts, and saved requests or full trajectories. Pricing constants and queue limits belong to those runs. Check them before any new dispatch. The repository excludes the local environment, credential files, raw workspaces, provider logs and large archives from this update.

## Source scope

This handoff combines the deployed December revision runtime, November 30 whole-task detection changes and December stream compaction. It uses portable mount paths and routes documented app-server startup failures through the existing session and output checks. The package is a reconstruction from those saved versions. Individual experiments used different snapshots. Cluster-specific recovery scripts and one-off adjudication notebooks are outside this handoff.
