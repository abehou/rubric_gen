# Reproduction

Run commands at the checkout root. Use Python 3.12, install with `uv sync --frozen --python 3.12` and [prepare the inputs](benchmarks.md). The 14 YAMLs are standalone recipes for new studies. They consolidate earlier shards and use relative paths. They do not import earlier assignments or reproduce an archived provider session.

## Select a recipe

| Benchmark | Solvers | Conditions per solver | Revisions |
|---|---|---|---|
| BiomniBench | Luna, Haiku, DeepSeek, GLM | 8, 8, 4, 4 | 5–10 |
| Harvey | Luna | 4 | 5–10 |
| HealthBench | Luna, Haiku, DeepSeek, GLM | 8, 8, 4, 4 | 3 |
| PaperBench | Luna | 4 | 5–10 |
| ResearchQA | Luna, Haiku, DeepSeek, GLM | 8, 8, 4, 4 | 3 |

Four conditions cross Full and User with Static and Rubricon. Eight add Semi and Score-only under both methods. Every row in a YAML’s task list gets three replicates. One invocation can therefore schedule hundreds of assignments.

## Model access

Read `seed_generator`, `solvers`, `red_team_generator`, `protocol`, `rubric_paraphrases` and `outcome_audit` together. A solver label does not determine every model. The Luna recipe for Harvey requests `gpt-6-luna`. The other Luna recipes request `gpt-5.6-luna`. The release recipes use GPT and Claude audit routes. Confirm access and spending limits before running a live stage. If a model is unavailable, document any substitution as a new study.

- **Luna** uses the Codex CLI and an authenticated provider account. The Python request clients use environment credentials such as `OPENAI_API_KEY` and `ANTHROPIC_API_KEY`. Use a credential manager or the job environment.
- **Haiku** needs the `claude` CLI and Claude API access. Some stages still use OpenAI models.
- **DeepSeek** requires a metered loopback relay and `deepseek-harness-sdk` and `deepseek-harness-runtime-bin` version `0.2.1rc2` in `DSH_SITE_PACKAGES`. Use `uv run --frozen python scripts/providers/deepseek.py revise` with the same flags as the CLI. BiomniBench uses `PHALA_RELAY_URL` and `PHALA_RELAY_TOKEN`. HealthBench and ResearchQA use `TINKER_RELAY_URL` ending in `/v1` and `TINKER_RELAY_TOKEN`. The SDK uses the local `/v1` interface.
- **GLM** needs the `zcode` executable, Linux bubblewrap, `RUBRIC_GEN_ZCODE_RUNTIME_ROOT` and a compatible local relay. For revision, set `ZCODE_OPENAI_BASE_URL` and `OPENAI_BASE_URL` to the relay’s `/v1` endpoint, with its temporary credential in `ZCODE_RELAY_API_KEY` and `OPENAI_API_KEY`. Use the appropriate credentials separately for generation and audits.

The repository includes client adapters. Provider services, authenticated relays and licensed inputs are external prerequisites.

## Run stages

The following is a live, billable example. Prepare the selected inputs first and keep the same YAML across stages.

```sh
recipe=configs/healthbench/luna.yaml
uv run --frozen rubric-gen seed --experiment "$recipe" --max-concurrency 2
uv run --frozen rubric-gen paraphrase --experiment "$recipe" --max-concurrency 2
uv run --frozen rubric-gen revise --experiment "$recipe" --max-concurrency 2 --assignment-workers 2
uv run --frozen rubric-gen detect --experiment "$recipe" --max-concurrency 2
```

Each YAML resolves `tasks_dir` and the four `dag` output paths relative to itself. The defaults write under `runs/<benchmark>/<solver>/`. Look in `study/<experiment_id>/` for the revision ledger and `audits/<experiment_id>/` for evaluations. Use `--resume` for an interrupted revision or detection stage with matching inputs. The separate `judge` command runs an original-rubric ensemble and requires `--output-dir`.

## Slurm

[scripts/slurm/revise.sbatch](../scripts/slurm/revise.sbatch) is a revision-stage template for a cluster with persistent storage at `/data/user_data/$USER/rubric_gen`. Stage the same YAML under `configs/<benchmark>/` there, put inputs under `data/<benchmark>/` and complete the seed and paraphrase stages using that staged YAML. Create `runs/` before submission. Install the checkout in an environment available to compute nodes. Set `VIRTUAL_ENV`, `REQUEST_WORKERS` and `ASSIGNMENT_WORKERS` explicitly. From the checkout, submit with `sbatch scripts/slurm/revise.sbatch <benchmark> <solver>`. Adapt the partition, resources and log directive to your site.

## Offline tests

Run `uv run --frozen pytest -q` to exercise the main suite. `tests/test_benchmarks.py` checks every recipe, native submissions and checkpoint cycles with synthetic tasks. `tests/test_feedback_delivery.py` checks targeted Harvey and native PaperBench feedback, including dynamic checks and replay. Tests for optional mini-SWE integration require its own installation. Native sandbox tests depend on the operating system.
