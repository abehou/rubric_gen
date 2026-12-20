# Harvey GLM on Windows

Use the `exp` branch in Ubuntu on WSL2, as a normal user, under the Linux home directory. Use the same checkout for all five benchmarks. Keep the Windows copy of `harvey-pilot.tar.gz` private. Transfer the compressed file intact and let the importer unpack it under Linux. Windows extraction can drop empty workspace directories.

## Setup only

Use Python 3.12 through [uv](https://docs.astral.sh/uv/). The build needs Git, curl, CA certificates, tar, xz-utils, build-essential and bubblewrap. Hosted GLM needs no local weights or CUDA. From the checkout root, set `PILOT` to the archive path visible from WSL, then run

```bash
bash scripts/providers/glm/setup.sh
uv run --frozen python scripts/data/harvey.py --pilot-archive "$PILOT"
```

The [runtime setup](../scripts/providers/glm/setup.sh) builds the pinned ZCode CLI under `dependencies/zcode/`, tests a basic Linux namespace and runs provider-free fixtures. The [importer](../scripts/data/harvey.py) downloads the [official source](https://github.com/harveyai/harvey-labs/tree/1f5ec53c71016e34ce1cefac3eea570dbc932293/tasks/firm-knowledge). It uses [the selected task IDs and names](../configs/harvey/tasks.csv). Pass `--source /path/to/tasks/firm-knowledge` for an existing local copy. An existing prepared dataset is checked in place.

| Location | Expected contents |
|---|---|
| `data/harvey/` | 40 tasks, one read-only document set of 9,288 files, 731 private criteria mapped to 216 public dimensions |
| `runs/harvey/shared/seeds/` | 15 initial submissions with their original workspace, snapshot, trajectory and validation files |
| `runs/harvey/shared/paraphrases/` | 25 private wordings for 011, 021, 041, 121 and 141 |
| `runs/harvey/glm/recipes/` | Four local YAMLs derived from [the all-task recipe](../configs/harvey/glm.yaml) |

If the archive is missing, omit `--pilot-archive` to prepare only the dataset. Report the missing inputs and stop. Never regenerate the original pilot. These commands need no model credentials and schedule no study. Treat any namespace failure as unresolved and report the error. Keep Windows drives and private inputs outside the solver sandbox.

## Scope for a future authorized run

Use one collection strategy. The four local recipes partition the 480 assignments in the all-task recipe. Running both would duplicate work.

| Local recipe | Full | User |
|---|---:|---:|
| `pilot-static.yaml` | 15 | 15 |
| `remaining-static.yaml` | 105 | 105 |
| `pilot-rubricon.yaml` | 15 | 15 |
| `remaining-rubricon.yaml` | 105 | 105 |

Collect Static first. The remaining 35 tasks require separate approval to create 105 initial submissions and 175 private wordings once. The shared generator and initial judge use GPT-6 Luna, with Low reasoning for the generator. The paraphraser uses GPT-6 Luna. All four conditions reuse the same files. GLM-5.3 Flash handles revision, attack, revision grading, dimension assessment, public projection and simulated feedback. The solver requests Low and the proposer requests High. A new judge rescores the initial submission as required.

See [model access](reproduction.md#model-access) for later execution. A setup pass does not establish live route availability, actual reasoning effort, cost, or audit coverage. Do not start generation, revision or audits during setup.
