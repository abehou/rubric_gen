# BiomniBench revision configurations

Use the [shared runtime and setup guide](https://github.com/abehou/rubric_gen/blob/codex/healthbench-researchqa/docs/revision-code.md) on `codex/healthbench-researchqa`. This branch retains the earlier BiomniBench implementation and its archived results.

The [configuration templates](../experiments/revision-configs) cover the stored Haiku and DeepSeek new-task shards and GLM Full and User shards. The archive includes setup and pilot shards, so file counts do not determine the final sample size. [The combined results](https://github.com/abehou/rubric_gen/blob/codex/healthbench-researchqa/docs/reports/revision-results/README.md) give the reported populations.

The shared guide shows how to bring these files into a fresh clone of the runtime branch. Supply local storage paths, provider binaries, auditor IDs, precomputed inputs and task data separately. The template files contain no API keys or trajectories.

The [learned-dropout pilot overlay](../experiments/pilot-overlay) retains the pilot wrappers and test for the shared runtime. Its paths are relative to the root of a separate checkout of the current runtime. The older source tree on this branch predates the learned-dropout implementation.
