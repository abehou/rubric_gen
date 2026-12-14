# BiomniBench configurations

Use the [shared runtime](https://github.com/abehou/rubric_gen/blob/codex/healthbench-researchqa/docs/revision-code.md) with the [BiomniBench templates](../experiments/revision-configs). The local source tree is an earlier implementation.

From a fresh clone of `codex/healthbench-researchqa`, import the templates with

```sh
git fetch origin codex/biomnibench-results
git archive FETCH_HEAD experiments/revision-configs | tar -x
```

[Configuration variables and inputs](https://github.com/abehou/rubric_gen/blob/codex/healthbench-researchqa/docs/revision-code.md#configuration-and-inputs) · [Pilot overlay](../experiments/pilot-overlay)
