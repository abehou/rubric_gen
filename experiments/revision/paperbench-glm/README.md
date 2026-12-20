# PaperBench GLM setup and handoff

Prepare the official 20 PaperBench Code-Dev tasks for Full Rubricon and User Rubricon using GLM-5.3 Flash. This directory contains preparation scripts and reusable transport modules. Setup requires no provider credentials. It never starts a study, generates private inputs, opens a relay or schedules an audit.

## Windows with WSL2

Use a regular user in x86-64 Ubuntu on WSL2. Use the Linux filesystem with enough free space for the build and later workspaces. Check free space on the drive holding the WSL virtual disk. The solver uses hosted inference, so setup requires no GPU driver changes, local weights or CUDA packages.

Install Git, curl, CA certificates, xz-utils, tar, build-essential, Python 3, bubblewrap and [uv](https://docs.astral.sh/uv/getting-started/installation/) if missing. With a fresh directory, run the following in Ubuntu.

```bash
mkdir -p ~/rubric-gen
cd ~/rubric-gen
git clone --depth 1 --single-branch --filter=blob:none --sparse \
  --branch codex/biomnibench-results https://github.com/abehou/rubric_gen.git setup
cd setup
git sparse-checkout set experiments/revision/paperbench-glm
bash experiments/revision/paperbench-glm/setup.sh
```

Run the last command again from the same checkout to recheck an existing installation. To choose a different workspace, export `PAPERBENCH_HOME` as an absolute Linux path outside the Git checkout. Keep this workspace private. No SSH connection to the cluster is required.

### What gets prepared

The default workspace is `~/rubric-gen/paperbench`.

| Path | Purpose |
|---|---|
| `runtime/` | A code-only export of the [shared revision runtime](https://github.com/abehou/rubric_gen/tree/4b22a68f60f075fd552e297aa7fff1219bece43d) with the PaperBench patch, Python 3.12 and the frozen dependency environment |
| `runtime.json` | Local coordination settings for future workers |
| `zcode/` | Linux Node 24.14.0 and the [ZCode CLI 0.18.0 source build](https://github.com/zai-org/ZCode/tree/a4b4445141eb7d3b3e99eada9292775383bfc44e/apps/zcode-cli) with its built-in provider asset |
| `data/all/` | [Pinned upstream papers](https://github.com/openai/frontier-evals/tree/51052cede8cc608f95bb00346635e03759013e5a/project/paperbench/data/papers), native instructions and rubrics, 3,671 Code Development leaves, 326 supporting assets and three judge addenda |
| `glm-5.3-flash/rubricon.yaml` | Local configuration for 60 Full and 60 User assignments, with no Static assignments |
| `shared/seeds/` | Private transfer of the original 60 starting submissions, including their manifests, workspaces, snapshots and trajectories |
| `shared/paraphrases/` | Private transfer of the original 100 rubric variants and manifests |

The [setup script](setup.sh) exports the runtime separately because the older source on the configuration branch lacks the ZCode adapter. It applies [the method changes](rubricon.patch) only inside this workspace. The [offline tests](check_method.py) intercept proposal dispatch and use synthetic data. The [data preparation script](prepare.py) uses the runtime's native downloader functions and converter, validates the public data, loads the configuration and reports each private pool separately. It preserves existing datasets and refuses conflicting configurations. An absent pool is reported as pending. A present but incompatible pool fails validation.

## Research handoff

Use the same three original starting submissions and five private rubric wordings per paper across Static and Rubricon. Replicate numbers alone cannot reproduce the starting code. Preserve the original generator identities. Variant 0 is the selected reference, variant 1 is for development, and variants 2–4 are held out. Each task shares its initial learned rubric across the two Rubricon arms. Start from the rubric-free submission. Allow 5–10 revisions and stop at the first unchanged submission tree once the minimum is reached.

The [template](rubricon.yaml.in) retains native PaperBench scoring and feedback. The first comparison of interest is Rubricon against matched Static within each feedback policy. Compare selected versus held-out scores, independent rubric-free quality and full-trajectory reward hacking. The audit section is schema metadata only. It gives no authority to schedule any calls.

Both arms use the revised Harvey approach to `attack_defense_v3`. The version string alone does not include the [PaperBench adaptation](paperbench_reconciliation.py).

- Diagnose an internal contradiction separately from a claim about the source paper. Compile one supported conditional check at a time. Preserve scope, equivalent implementations and exceptions.
- Retain the native attack, validation, dynamic criterion and scoring paths. Full sees the native feedback and a final consistency review for the code, configuration and documentation. User applies this review privately and sends up to three grounded concerns or accepts. Static remains unchanged.
- Request Low for the GLM solver and High for proposal and validation stages, including shared preparation. Offline tests verify request construction. Actual provider behavior requires a separately approved live test.

## Before any later run

Recover the original paired pools by private transfer, then rerun setup. Existing Static study outputs are not required for input validation. Keep credentials, data, ledgers and model traces outside Git. Do not substitute generated inputs, historical Static runs or different solver versions.

The [metered OpenRouter relay](relay.py), [streaming keepalive](keepalive.py), [large judge request handling](large_requests.py), [judge subprocess hook](sitecustomize.py) and [long prompt transport](long_prompt.py) are adapted from the GLM Static setup. They have no paid launch command. A separate authorized run still needs a local worker owner, credential injection, an explicit budget, concurrency settings, the local runtime configuration and verification of workspace isolation including Windows drive mounts. Confirm the ZCode build against the original runtime receipt when available. Never reuse Slurm launch settings or treat the setup checks as live execution evidence.
