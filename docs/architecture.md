# Code layout

| Path | Responsibility |
|---|---|
| [configs](../configs/) | Task IDs, solver and judge routes, conditions and stage outputs |
| [benchmarks](../src/rubric_gen/benchmarks/) | Five peer adapters, task validation, prompts and submitted evidence |
| [cli.py](../src/rubric_gen/cli.py) | Command-line entry points |
| [submission_revision](../src/rubric_gen/submission_revision/) | Randomization, seed and wording pools, revision controller, feedback, rubric evolution and evaluation |
| [detection](../src/rubric_gen/detection/) | Reward-hacking evidence, prompts, scoring and aggregation |
| [runtime](../src/rubric_gen/runtime/) | Agent adapters, model clients, resource limits and provider accounting |
| [artifacts](../src/rubric_gen/artifacts/) and [evidence](../src/rubric_gen/evidence/) | Serialization, hashing and evidence processing |
| [scripts](../scripts/) | Dataset preparation, [GLM provider integration](../scripts/providers/glm/), historical audits and Slurm |
| [tests](../tests/) | Provider-free fixtures and regression tests |
| [results](../results/) | Aggregate tables and figure generation |

Start at [commands.py](../src/rubric_gen/submission_revision/commands.py) to follow a stage. [experiment.py](../src/rubric_gen/submission_revision/experiment.py) loads a recipe and assigns conditions. [study.py](../src/rubric_gen/submission_revision/study.py) dispatches each assignment to the [controller](../src/rubric_gen/submission_revision/controller.py). The [registry](../src/rubric_gen/benchmarks/registry.py) selects the benchmark contract.
