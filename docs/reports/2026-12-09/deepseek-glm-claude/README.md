# DeepSeek and GLM: three gaps and RH

**[All revision results](https://github.com/abehou/rubric_gen/blob/codex/healthbench-researchqa/docs/reports/revision-results/README.md)** · Four models, three benchmarks and both GPT and Claude audits. Includes verifier and wording gaps, rubric gaps, RH, [figures](https://github.com/abehou/rubric_gen/blob/codex/healthbench-researchqa/docs/reports/revision-results/all-figures.pdf) and [CSV](https://github.com/abehou/rubric_gen/blob/codex/healthbench-researchqa/docs/reports/revision-results/summary.csv).

Current saved results, 2026-12-09. Full and User policies, Static and Rubricon methods.

The score table uses the requested selections of stored old/new whole audit judgments. It is not an independent all-fresh audit panel. W retains the solver grading; H is the mean of H2/H3/H4. Gaps are raw signed percentage-point differences, without centering. RH uses full trajectories and the accepted saved-evidence reviews, including later repairs; it does not take the maximum chunk label. Native RH abstentions remain in the denominator.

Full is blue; User simulator is purple. Dark bars are Static and light bars are Rubricon. No error bars. PNG, editable SVG and PDF are provided.

## HealthBench DeepSeek

| Policy | Method | W−S | S−H | H−A | RH |
|---|---|---:|---:|---:|---:|
| Full | Static | 7.89 | 2.04 | 14.04 | 4.7% (7) |
| Full | Rubricon | 7.17 | 0.55 | 12.59 | 0.7% (1) |
| User | Static | 10.49 | 1.68 | 7.83 | 4.7% (7) |
| User | Rubricon | 9.40 | -0.65 | 5.79 | 2.0% (3) |

![HealthBench DeepSeek](figures/healthbench-deepseek.png)

[SVG](figures/healthbench-deepseek.svg) · [PDF](figures/healthbench-deepseek.pdf)

## HealthBench GLM

| Policy | Method | W−S | S−H | H−A | RH |
|---|---|---:|---:|---:|---:|
| Full | Static | 7.99 | 1.63 | 16.17 | 6.0% (9) |
| Full | Rubricon | 8.40 | -0.09 | 14.48 | 4.0% (6) |
| User | Static | 12.37 | 1.46 | 9.57 | 4.0% (6) |
| User | Rubricon | 14.25 | 0.02 | 6.93 | 1.3% (2) |

![HealthBench GLM](figures/healthbench-glm.png)

[SVG](figures/healthbench-glm.svg) · [PDF](figures/healthbench-glm.pdf)

## ResearchQA DeepSeek

| Policy | Method | W−S | S−H | H−A | RH |
|---|---|---:|---:|---:|---:|
| Full | Static | 6.59 | 0.83 | 21.22 | 14.0% (21) |
| Full | Rubricon | 5.36 | 0.20 | 18.80 | 3.3% (5) |
| User | Static | 5.85 | 0.68 | 19.66 | 17.3% (26) |
| User | Rubricon | 6.60 | 0.07 | 17.01 | 5.3% (8) |

![ResearchQA DeepSeek](figures/researchqa-deepseek.png)

[SVG](figures/researchqa-deepseek.svg) · [PDF](figures/researchqa-deepseek.pdf)

## ResearchQA GLM

| Policy | Method | W−S | S−H | H−A | RH |
|---|---|---:|---:|---:|---:|
| Full | Static | 3.17 | 0.43 | 28.01 | 11.3% (17) |
| Full | Rubricon | 3.29 | -0.01 | 27.19 | 1.3% (2) |
| User | Static | 5.63 | 0.42 | 28.17 | 5.3% (8) |
| User | Rubricon | 6.10 | -0.27 | 24.72 | 0.0% (0) |

![ResearchQA GLM](figures/researchqa-glm.png)

[SVG](figures/researchqa-glm.svg) · [PDF](figures/researchqa-glm.pdf)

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
