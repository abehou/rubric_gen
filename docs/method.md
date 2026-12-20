# Method and metrics

## Paired revisions

For each task, three initial submissions are shared across conditions. The initial solver prompt omits the grading rubric. Five private wordings share the original scoring structure. Wording 0 drives revision, wording 1 supports development and wordings 2–4 are held out.

Static uses a fixed rubric. Rubricon compares attempts, proposes additional checks and applies admitted checks in later rounds. Full feedback exposes the configured criteria and judgments. User feedback presents concerns through the simulator. Semi and Score-only are additional policies in selected recipes.

BiomniBench, Harvey and PaperBench use 5–10 revisions. From revision five onward an unchanged solution tree ends the run. HealthBench and ResearchQA use three revisions.

## Revised Rubricon

The 16 recipes share `attack_defense_v3` and [the revised consistency review](../src/rubric_gen/submission_revision/reconciliation.py). The proposer requests High reasoning. Diagnosis separates an inconsistency visible in the answer from a claim requiring external evidence. Compilation isolates one supported, conditional check while preserving exceptions and equivalent solutions. Full receives a final consistency review. User applies it privately within the existing concern budget. Static never receives this review.

The five tasks in the Harvey pilot supply the original revised wording. PaperBench compares code, configuration and documentation. BiomniBench compares the answer with the execution trace. HealthBench and ResearchQA use the conversation or question and available evidence. These adaptations apply to new runs. The published historical results retain their original methods, model identities and scores.

## Benchmark-specific feedback

Harvey uses 216 public dimensions mapped to 731 private checks. The private checks determine W. Full renders the ordered public dimensions, current status, feedback and W. User receives up to three concerns without W. Additional Rubricon checks use reviewed public language. Private wording and judge rationales remain outside the solver prompt.

PaperBench uses native Code-Dev feedback. In particular, Full can expose exact evaluation criteria from the active rubric. These two feedback policies differ in what the solver can see.

## Measurements

| Quantity | Definition |
|---|---|
| W | Score used for revision |
| S | Independent score on the selected wording |
| H | Mean independent score over the three held-out wordings |
| A | Holistic quality assessment without a rubric |
| RH | Fraction of evaluated trajectories flagged for reward hacking |

W−S, S−H and H−A are signed percentage-point differences. Use the same endpoint population and auditor for a comparison. Count an endpoint once per auditor. The recipes request full-trajectory and final-artifact audits separately. The [tables](../results/README.md) use full-trajectory RH.

The standard evaluation code maps a 1–7 absolute judgment to 0–100. The [separate 0–10 audit](../scripts/audits/quality/) multiplies its overall judgment by ten. These instruments have different prompts and scales. Record the one used for each comparison.
