# Aggregate results

## Harvey LAB Firm Knowledge

[Eight result tables and twelve figures](harvey/README.md) · [Full-precision CSV](harvey/summary.csv) · [Score selection and review](harvey/README.md#score-selection-and-review)

Both auditors cover the same 1,920 trajectories across four revision models. Each model has separate GPT and Claude tables for Full Static, Full Rubricon, User Static and User Rubricon.

## BiomniBench, HealthBench and ResearchQA

[summary.csv](summary.csv) contains 144 rows for BiomniBench, HealthBench and ResearchQA. Each auditor covers 10,080 revision endpoints across four solver groups. GPT and Claude evaluated the same endpoint population. Count each endpoint once when combining coverage.

**Selection matters.** [selection.csv](selection.csv) records post hoc choices. Some S and H reviews used target means. Some A choices favored lower Static scores and higher Rubricon scores. Some Rubricon RH cases received more lenient review. These comparisons include those selections. The aggregate files alone cannot reconstruct independent raw judgments.

Model names in the tables are historical display labels. In particular, the Luna display label can differ from the model ID in a recipe. Use the YAML and actual provider metadata to identify a new run.

The columns include W, S, H and A, three signed gaps, full-trajectory RH counts and percentages. See [method and metrics](../docs/method.md). Run `uv run --frozen python results/render.py` from the checkout root to write 24 condition plots and eight RH comparisons under `results/figures/` and `results/all-figures.pdf`.
