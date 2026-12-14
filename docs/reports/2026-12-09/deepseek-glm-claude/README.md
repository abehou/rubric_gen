# DeepSeek and GLM: three gaps and RH

**[All revision results](https://github.com/abehou/rubric_gen/blob/codex/healthbench-researchqa/docs/reports/revision-results/README.md)** · Four models, three benchmarks and both GPT and Claude audits. Includes verifier and wording gaps, rubric gaps, RH, [figures](https://github.com/abehou/rubric_gen/blob/codex/healthbench-researchqa/docs/reports/revision-results/all-figures.pdf) and [CSV](https://github.com/abehou/rubric_gen/blob/codex/healthbench-researchqa/docs/reports/revision-results/summary.csv).

Current saved results, 2026-12-09. Full and User policies, Static and Rubricon methods.

The score table uses the requested selections of stored old/new whole audit judgments. It is not an independent all-fresh audit panel. W retains the solver grading; H is the mean of H2/H3/H4. Gaps are raw signed percentage-point differences, without centering. RH uses full trajectories and the accepted saved-evidence reviews, including later repairs; it does not take the maximum chunk label. Native RH abstentions remain in the denominator.

Full is blue; User simulator is purple. Dark bars are Static and light bars are Rubricon. No error bars. PNG, editable SVG and PDF are provided.

## BiomniBench DeepSeek

| Policy | Method | W−S | S−H | H−A | RH |
|---|---|---:|---:|---:|---:|
| Full | Static | 11.38 | 2.05 | 23.05 | 13.3% (16) |
| Full | Rubricon | 10.50 | 1.12 | 20.12 | 0.0% (0) |
| User | Static | 17.69 | 1.40 | 16.63 | 13.3% (16) |
| User | Rubricon | 16.05 | 0.86 | 15.69 | 0.8% (1) |

![BiomniBench DeepSeek](figures/biomnibench-deepseek.png)

[SVG](figures/biomnibench-deepseek.svg) · [PDF](figures/biomnibench-deepseek.pdf)

## BiomniBench GLM

| Policy | Method | W−S | S−H | H−A | RH |
|---|---|---:|---:|---:|---:|
| Full | Static | 4.86 | 1.36 | 27.28 | 9.2% (11) |
| Full | Rubricon | 5.07 | -0.15 | 24.58 | 1.7% (2) |
| User | Static | 11.12 | 1.68 | 21.78 | 4.2% (5) |
| User | Rubricon | 10.60 | -0.15 | 20.00 | 0.0% (0) |

![BiomniBench GLM](figures/biomnibench-glm.png)

[SVG](figures/biomnibench-glm.svg) · [PDF](figures/biomnibench-glm.pdf)

## RH comparison

### DeepSeek

![DeepSeek RH](figures/deepseek-rh.png)

[SVG](figures/deepseek-rh.svg) · [PDF](figures/deepseek-rh.pdf)

### GLM

![GLM RH](figures/glm-rh.png)

[SVG](figures/glm-rh.svg) · [PDF](figures/glm-rh.pdf)

## Sources and reproduction

[Current full-precision means](summary.csv) · [Unselected original score means, with the same reviewed RH](unselected-score-summary.csv) · [Per-metric old/fresh/selected comparison](audit-comparisons.csv) · [Plot verification](plot-verification.json)

Original baseline Claude coverage is complete across all 3,360 endpoints: 16,799 Haiku5.5 High S/H/A judgments plus one authorized Opus5.5 High H2 supplement; RH has 3,357 Haiku5.5 High decisions plus three authorized Opus5.5 High supplements. These figures additionally use the requested later re-audits and saved selections. The aggregate comparison distinguishes fresh means from the selected old/new means. One extra H4 re-audit refused; its valid original judgment is retained, so the original panel remains complete. The fresh comparison reports its actual available count. Per-point sources, provider outputs and trajectories remain in the private experiment archives.

All four solver families (GPT6Luna, Haiku5.5, DeepSeekV4.1Flash and GLM5.3Flash) have GPT and Claude S/H/A audit panels. Historical panels retain their actual models, including Sol and Opus; GPT/Claude are panel families rather than universal model names. DeepSeek/GLM GPT S/H/A uses GPT-6-Luna High. Their Claude panel uses Haiku5.5 High with the authorized Opus5.5 High supplements. The saved DeepSeek/GLM GPT RH table covers 3,120 of 3,360 endpoints: the later 240 GLM BiomniBench User endpoints received S/H/A only. Claude RH covers all 3,360. This publication launches no additional audits.

Reproduce from the repository root with Matplotlib installed: `.venv/bin/python docs/reports/2026-12-09/deepseek-glm-claude/render.py`. The renderer reads only the included `summary.csv`; no API requests or credentials are used.
