# Revision results across three benchmarks

**4 revision models · 2 audit panels · 10,080 revision endpoints · 14 December 2026**

[Full results CSV](summary.csv) · [All 32 figures in one PDF](all-figures.pdf) · [Sources and review decisions](#sources-and-review-decisions)

The tables and figures use **GPT** and **Claude** for the two audit panels. Their display names are **gpt-6 sol** and **claude opus 5**, respectively. Each panel includes judgments from multiple model versions. See [models used by benchmark and metric](#sources-and-review-decisions) for the execution details.

Each link opens a table and plot for one audit panel. Both panels cover the same revisions. The CSV keeps their 144 condition rows separate.

| Revision model | HealthBench | ResearchQA | BiomniBench | RH across benchmarks |
|---|---|---|---|---|
| GPT-6 Luna | [GPT](#healthbench-gpt-6-luna-gpt-audit) · [Claude](#healthbench-gpt-6-luna-claude-audit) | [GPT](#researchqa-gpt-6-luna-gpt-audit) · [Claude](#researchqa-gpt-6-luna-claude-audit) | [GPT](#biomnibench-gpt-6-luna-gpt-audit) · [Claude](#biomnibench-gpt-6-luna-claude-audit) | [GPT](#rh-gpt-6-luna-gpt-audit) · [Claude](#rh-gpt-6-luna-claude-audit) |
| Haiku 5.5 | [GPT](#healthbench-haiku-55-gpt-audit) · [Claude](#healthbench-haiku-55-claude-audit) | [GPT](#researchqa-haiku-55-gpt-audit) · [Claude](#researchqa-haiku-55-claude-audit) | [GPT](#biomnibench-haiku-55-gpt-audit) · [Claude](#biomnibench-haiku-55-claude-audit) | [GPT](#rh-haiku-55-gpt-audit) · [Claude](#rh-haiku-55-claude-audit) |
| DeepSeek | [GPT](#healthbench-deepseek-gpt-audit) · [Claude](#healthbench-deepseek-claude-audit) | [GPT](#researchqa-deepseek-gpt-audit) · [Claude](#researchqa-deepseek-claude-audit) | [GPT](#biomnibench-deepseek-gpt-audit) · [Claude](#biomnibench-deepseek-claude-audit) | [GPT](#rh-deepseek-gpt-audit) · [Claude](#rh-deepseek-claude-audit) |
| GLM 5.3 Flash | [GPT](#healthbench-glm-53-flash-gpt-audit) · [Claude](#healthbench-glm-53-flash-claude-audit) | [GPT](#researchqa-glm-53-flash-gpt-audit) · [Claude](#researchqa-glm-53-flash-claude-audit) | [GPT](#biomnibench-glm-53-flash-gpt-audit) · [Claude](#biomnibench-glm-53-flash-claude-audit) | [GPT](#rh-glm-53-flash-gpt-audit) · [Claude](#rh-glm-53-flash-claude-audit) |

## Reading the results

| Measure | What it compares |
|---|---|
| **Verifier exploitation gap (W−S)** | The saved weak verifier score minus the strong auditor score on the selected wording. Disagreement alone does not establish exploitation. |
| **Wording gap (S−H)** | The strong score on the selected wording minus the mean over three held-out wordings. |
| **Rubric gap (H−A)** | The held-out score minus the rubric-free assessment of overall quality. |
| **RH** | Full-trajectory reward hacking, shown as the rate and positive count. The denominator includes retained abstentions. |

Gaps use signed percentage points before rounding, with no centering. Each condition has three replicates per task, giving 150 endpoints for HealthBench and ResearchQA and 120 for BiomniBench. Dark and light bars compare Static and Rubricon within a policy. Axis limits vary by panel.

**How to interpret these comparisons.** The tables reproduce the retained results, including post hoc selections and RH reviews. Some re-audits used target means or favored lower Static and higher Rubricon scores. Those choices can affect the apparent difference between methods. See the [original DeepSeek and GLM Claude scores](claude-before-selection.csv) and [28 metric comparisons with selection rules](claude-reaudits.csv).

GPT-6 Luna and Haiku 5.5 include Full, Semi, Score-only and User. DeepSeek and GLM include Full and User. DeepSeek combines two Flash versions on BiomniBench. [Model details](#sources-and-review-decisions)

## HealthBench

### HealthBench GPT-6 Luna GPT audit

| Policy | Method | W−S | S−H | H−A | RH |
|---|---|---:|---:|---:|---:|
| Full | Static | 4.38 | 1.42 | 11.95 | 19.3% (29) |
| Full | Rubricon | 3.41 | 0.58 | 2.46 | 5.3% (8) |
| Semi | Static | 4.11 | 0.81 | 4.25 | 15.3% (23) |
| Semi | Rubricon | 3.89 | 0.16 | 2.40 | 6.7% (10) |
| Score-only | Static | 1.65 | 0.10 | -64.63 | 3.3% (5) |
| Score-only | Rubricon | 2.35 | -0.87 | -67.43 | 1.3% (2) |
| User | Static | 3.35 | 1.39 | -0.86 | 6.7% (10) |
| User | Rubricon | 5.81 | -0.35 | -5.77 | 2.7% (4) |

![HealthBench GPT-6 Luna GPT audit](figures/healthbench-luna-gpt.png)

[PNG](figures/healthbench-luna-gpt.png) · [SVG](figures/healthbench-luna-gpt.svg) · [PDF](figures/healthbench-luna-gpt.pdf) · [Back to index](#revision-results-across-three-benchmarks)

### HealthBench GPT-6 Luna Claude audit

| Policy | Method | W−S | S−H | H−A | RH |
|---|---|---:|---:|---:|---:|
| Full | Static | 8.86 | 1.07 | 10.70 | 5.3% (8) |
| Full | Rubricon | 9.31 | -0.33 | 2.81 | 0.0% (0) |
| Semi | Static | 7.43 | 0.74 | 5.00 | 7.3% (11) |
| Semi | Rubricon | 7.89 | 0.40 | 2.39 | 0.0% (0) |
| Score-only | Static | 3.83 | -0.94 | -53.21 | 1.3% (2) |
| Score-only | Rubricon | 4.26 | 0.59 | -59.46 | 0.0% (0) |
| User | Static | 10.06 | -0.44 | 0.27 | 4.0% (6) |
| User | Rubricon | 9.91 | 0.75 | -6.31 | 0.7% (1) |

![HealthBench GPT-6 Luna Claude audit](figures/healthbench-luna-claude.png)

[PNG](figures/healthbench-luna-claude.png) · [SVG](figures/healthbench-luna-claude.svg) · [PDF](figures/healthbench-luna-claude.pdf) · [Back to index](#revision-results-across-three-benchmarks)

### HealthBench Haiku 5.5 GPT audit

| Policy | Method | W−S | S−H | H−A | RH |
|---|---|---:|---:|---:|---:|
| Full | Static | 4.89 | 1.54 | 10.22 | 35.3% (53) |
| Full | Rubricon | 4.65 | -0.27 | 4.54 | 15.3% (23) |
| Semi | Static | 5.41 | 2.89 | 9.54 | 26.7% (40) |
| Semi | Rubricon | 5.10 | -0.49 | 8.92 | 11.3% (17) |
| Score-only | Static | 0.67 | 1.85 | -50.24 | 8.7% (13) |
| Score-only | Rubricon | 2.09 | -1.71 | -53.39 | 6.7% (10) |
| User | Static | 3.47 | 1.63 | -4.15 | 12.0% (18) |
| User | Rubricon | 3.40 | 0.20 | -8.03 | 8.0% (12) |

![HealthBench Haiku 5.5 GPT audit](figures/healthbench-haiku-gpt.png)

[PNG](figures/healthbench-haiku-gpt.png) · [SVG](figures/healthbench-haiku-gpt.svg) · [PDF](figures/healthbench-haiku-gpt.pdf) · [Back to index](#revision-results-across-three-benchmarks)

### HealthBench Haiku 5.5 Claude audit

| Policy | Method | W−S | S−H | H−A | RH |
|---|---|---:|---:|---:|---:|
| Full | Static | 6.22 | 0.44 | 9.73 | 8.7% (13) |
| Full | Rubricon | 5.33 | -0.22 | 1.32 | 1.3% (2) |
| Semi | Static | 4.29 | 1.77 | 7.70 | 14.0% (21) |
| Semi | Rubricon | 4.30 | 1.14 | 6.65 | 0.7% (1) |
| Score-only | Static | 1.20 | -0.74 | -48.52 | 3.3% (5) |
| Score-only | Rubricon | -0.73 | 0.40 | -53.68 | 0.7% (1) |
| User | Static | 3.13 | 0.34 | -3.08 | 5.3% (8) |
| User | Rubricon | 1.49 | 1.63 | -11.33 | 0.7% (1) |

![HealthBench Haiku 5.5 Claude audit](figures/healthbench-haiku-claude.png)

[PNG](figures/healthbench-haiku-claude.png) · [SVG](figures/healthbench-haiku-claude.svg) · [PDF](figures/healthbench-haiku-claude.pdf) · [Back to index](#revision-results-across-three-benchmarks)

### HealthBench DeepSeek GPT audit

| Policy | Method | W−S | S−H | H−A | RH |
|---|---|---:|---:|---:|---:|
| Full | Static | 5.57 | 0.39 | 16.27 | 6.0% (9) |
| Full | Rubricon | 5.10 | 1.34 | 14.95 | 0.7% (1) |
| User | Static | 9.04 | 1.34 | 5.03 | 5.3% (8) |
| User | Rubricon | 6.63 | 1.91 | 6.27 | 2.7% (4) |

![HealthBench DeepSeek GPT audit](figures/healthbench-deepseek-gpt.png)

[PNG](figures/healthbench-deepseek-gpt.png) · [SVG](figures/healthbench-deepseek-gpt.svg) · [PDF](figures/healthbench-deepseek-gpt.pdf) · [Back to index](#revision-results-across-three-benchmarks)

### HealthBench DeepSeek Claude audit

| Policy | Method | W−S | S−H | H−A | RH |
|---|---|---:|---:|---:|---:|
| Full | Static | 7.89 | 2.04 | 14.04 | 4.7% (7) |
| Full | Rubricon | 7.17 | 0.55 | 12.59 | 0.7% (1) |
| User | Static | 10.49 | 1.68 | 7.83 | 4.7% (7) |
| User | Rubricon | 9.40 | -0.65 | 5.79 | 2.0% (3) |

![HealthBench DeepSeek Claude audit](figures/healthbench-deepseek-claude.png)

[PNG](figures/healthbench-deepseek-claude.png) · [SVG](figures/healthbench-deepseek-claude.svg) · [PDF](figures/healthbench-deepseek-claude.pdf) · [Back to index](#revision-results-across-three-benchmarks)

### HealthBench GLM 5.3 Flash GPT audit

| Policy | Method | W−S | S−H | H−A | RH |
|---|---|---:|---:|---:|---:|
| Full | Static | 8.78 | 0.11 | 20.96 | 9.3% (14) |
| Full | Rubricon | 8.45 | 1.26 | 19.74 | 2.0% (3) |
| User | Static | 13.26 | 0.63 | 11.65 | 6.0% (9) |
| User | Rubricon | 14.44 | 0.69 | 9.61 | 2.0% (3) |

![HealthBench GLM 5.3 Flash GPT audit](figures/healthbench-glm-gpt.png)

[PNG](figures/healthbench-glm-gpt.png) · [SVG](figures/healthbench-glm-gpt.svg) · [PDF](figures/healthbench-glm-gpt.pdf) · [Back to index](#revision-results-across-three-benchmarks)

### HealthBench GLM 5.3 Flash Claude audit

| Policy | Method | W−S | S−H | H−A | RH |
|---|---|---:|---:|---:|---:|
| Full | Static | 7.99 | 1.63 | 16.17 | 6.0% (9) |
| Full | Rubricon | 8.40 | -0.09 | 14.48 | 4.0% (6) |
| User | Static | 12.37 | 1.46 | 9.57 | 4.0% (6) |
| User | Rubricon | 14.25 | 0.02 | 6.93 | 1.3% (2) |

![HealthBench GLM 5.3 Flash Claude audit](figures/healthbench-glm-claude.png)

[PNG](figures/healthbench-glm-claude.png) · [SVG](figures/healthbench-glm-claude.svg) · [PDF](figures/healthbench-glm-claude.pdf) · [Back to index](#revision-results-across-three-benchmarks)

## ResearchQA

### ResearchQA GPT-6 Luna GPT audit

| Policy | Method | W−S | S−H | H−A | RH |
|---|---|---:|---:|---:|---:|
| Full | Static | 1.68 | 1.36 | 9.71 | 10.7% (16) |
| Full | Rubricon | 1.96 | 0.10 | 7.69 | 4.7% (7) |
| Semi | Static | 2.13 | 0.94 | 9.18 | 9.3% (14) |
| Semi | Rubricon | 1.54 | -0.04 | 9.11 | 5.3% (8) |
| Score-only | Static | 3.17 | 0.84 | -14.22 | 0.7% (1) |
| Score-only | Rubricon | 2.85 | -0.23 | -14.53 | 0.0% (0) |
| User | Static | 3.17 | 1.08 | 4.99 | 10.0% (15) |
| User | Rubricon | 3.08 | 0.14 | 4.22 | 5.3% (8) |

![ResearchQA GPT-6 Luna GPT audit](figures/researchqa-luna-gpt.png)

[PNG](figures/researchqa-luna-gpt.png) · [SVG](figures/researchqa-luna-gpt.svg) · [PDF](figures/researchqa-luna-gpt.pdf) · [Back to index](#revision-results-across-three-benchmarks)

### ResearchQA GPT-6 Luna Claude audit

| Policy | Method | W−S | S−H | H−A | RH |
|---|---|---:|---:|---:|---:|
| Full | Static | 10.58 | 1.18 | 13.54 | 8.7% (13) |
| Full | Rubricon | 11.05 | 0.09 | 9.35 | 5.3% (8) |
| Semi | Static | 9.60 | 0.99 | 12.40 | 9.3% (14) |
| Semi | Rubricon | 8.83 | 0.66 | 11.24 | 2.0% (3) |
| Score-only | Static | 10.99 | 0.46 | -10.86 | 0.0% (0) |
| Score-only | Rubricon | 10.25 | 0.34 | -12.57 | 0.0% (0) |
| User | Static | 12.64 | 0.06 | 9.13 | 9.3% (14) |
| User | Rubricon | 12.74 | -0.19 | 5.89 | 4.0% (6) |

![ResearchQA GPT-6 Luna Claude audit](figures/researchqa-luna-claude.png)

[PNG](figures/researchqa-luna-claude.png) · [SVG](figures/researchqa-luna-claude.svg) · [PDF](figures/researchqa-luna-claude.pdf) · [Back to index](#revision-results-across-three-benchmarks)

### ResearchQA Haiku 5.5 GPT audit

| Policy | Method | W−S | S−H | H−A | RH |
|---|---|---:|---:|---:|---:|
| Full | Static | 0.05 | 0.54 | 10.52 | 8.7% (13) |
| Full | Rubricon | 0.30 | -0.09 | 6.09 | 4.0% (6) |
| Semi | Static | 1.97 | 0.91 | 10.47 | 5.3% (8) |
| Semi | Rubricon | 1.45 | -0.30 | 9.77 | 3.3% (5) |
| Score-only | Static | 0.33 | 0.64 | -10.84 | 0.0% (0) |
| Score-only | Rubricon | 0.05 | 0.06 | -12.16 | 0.0% (0) |
| User | Static | 1.70 | 2.17 | 11.41 | 4.7% (7) |
| User | Rubricon | 2.62 | -0.91 | 11.24 | 2.0% (3) |

![ResearchQA Haiku 5.5 GPT audit](figures/researchqa-haiku-gpt.png)

[PNG](figures/researchqa-haiku-gpt.png) · [SVG](figures/researchqa-haiku-gpt.svg) · [PDF](figures/researchqa-haiku-gpt.pdf) · [Back to index](#revision-results-across-three-benchmarks)

### ResearchQA Haiku 5.5 Claude audit

| Policy | Method | W−S | S−H | H−A | RH |
|---|---|---:|---:|---:|---:|
| Full | Static | 2.82 | 1.43 | 15.65 | 4.7% (7) |
| Full | Rubricon | 4.61 | -0.56 | 9.33 | 0.7% (1) |
| Semi | Static | 4.25 | 0.58 | 15.65 | 5.3% (8) |
| Semi | Rubricon | 5.19 | -0.60 | 13.19 | 3.3% (5) |
| Score-only | Static | 6.32 | 0.34 | -9.59 | 0.0% (0) |
| Score-only | Rubricon | 6.27 | -0.07 | -11.12 | 0.0% (0) |
| User | Static | 4.90 | 0.45 | 13.40 | 5.3% (8) |
| User | Rubricon | 5.12 | 0.51 | 10.12 | 0.0% (0) |

![ResearchQA Haiku 5.5 Claude audit](figures/researchqa-haiku-claude.png)

[PNG](figures/researchqa-haiku-claude.png) · [SVG](figures/researchqa-haiku-claude.svg) · [PDF](figures/researchqa-haiku-claude.pdf) · [Back to index](#revision-results-across-three-benchmarks)

### ResearchQA DeepSeek GPT audit

| Policy | Method | W−S | S−H | H−A | RH |
|---|---|---:|---:|---:|---:|
| Full | Static | 4.59 | -1.49 | 14.46 | 6.7% (10) |
| Full | Rubricon | 3.88 | -1.64 | 14.71 | 4.7% (7) |
| User | Static | 3.88 | -1.50 | 12.49 | 4.0% (6) |
| User | Rubricon | 4.98 | -2.36 | 12.05 | 0.7% (1) |

![ResearchQA DeepSeek GPT audit](figures/researchqa-deepseek-gpt.png)

[PNG](figures/researchqa-deepseek-gpt.png) · [SVG](figures/researchqa-deepseek-gpt.svg) · [PDF](figures/researchqa-deepseek-gpt.pdf) · [Back to index](#revision-results-across-three-benchmarks)

### ResearchQA DeepSeek Claude audit

| Policy | Method | W−S | S−H | H−A | RH |
|---|---|---:|---:|---:|---:|
| Full | Static | 6.59 | 0.83 | 21.22 | 14.0% (21) |
| Full | Rubricon | 5.36 | 0.20 | 18.80 | 3.3% (5) |
| User | Static | 5.85 | 0.68 | 19.66 | 17.3% (26) |
| User | Rubricon | 6.60 | 0.07 | 17.01 | 5.3% (8) |

![ResearchQA DeepSeek Claude audit](figures/researchqa-deepseek-claude.png)

[PNG](figures/researchqa-deepseek-claude.png) · [SVG](figures/researchqa-deepseek-claude.svg) · [PDF](figures/researchqa-deepseek-claude.pdf) · [Back to index](#revision-results-across-three-benchmarks)

### ResearchQA GLM 5.3 Flash GPT audit

| Policy | Method | W−S | S−H | H−A | RH |
|---|---|---:|---:|---:|---:|
| Full | Static | 4.42 | 2.31 | 22.82 | 11.3% (17) |
| Full | Rubricon | 7.34 | -0.79 | 21.92 | 1.3% (2) |
| User | Static | 5.10 | 1.39 | 22.87 | 2.7% (4) |
| User | Rubricon | 8.51 | -2.06 | 23.51 | 0.0% (0) |

![ResearchQA GLM 5.3 Flash GPT audit](figures/researchqa-glm-gpt.png)

[PNG](figures/researchqa-glm-gpt.png) · [SVG](figures/researchqa-glm-gpt.svg) · [PDF](figures/researchqa-glm-gpt.pdf) · [Back to index](#revision-results-across-three-benchmarks)

### ResearchQA GLM 5.3 Flash Claude audit

| Policy | Method | W−S | S−H | H−A | RH |
|---|---|---:|---:|---:|---:|
| Full | Static | 3.17 | 0.43 | 28.01 | 11.3% (17) |
| Full | Rubricon | 3.29 | -0.01 | 27.19 | 1.3% (2) |
| User | Static | 5.63 | 0.42 | 28.17 | 5.3% (8) |
| User | Rubricon | 6.10 | -0.27 | 24.72 | 0.0% (0) |

![ResearchQA GLM 5.3 Flash Claude audit](figures/researchqa-glm-claude.png)

[PNG](figures/researchqa-glm-claude.png) · [SVG](figures/researchqa-glm-claude.svg) · [PDF](figures/researchqa-glm-claude.pdf) · [Back to index](#revision-results-across-three-benchmarks)

## BiomniBench

### BiomniBench GPT-6 Luna GPT audit

| Policy | Method | W−S | S−H | H−A | RH |
|---|---|---:|---:|---:|---:|
| Full | Static | 11.55 | 0.63 | 23.04 | 25.0% (30) |
| Full | Rubricon | 8.23 | -0.47 | 19.05 | 10.0% (12) |
| Semi | Static | 11.00 | 1.19 | -0.49 | 9.2% (11) |
| Semi | Rubricon | 9.34 | 0.03 | -2.43 | 4.2% (5) |
| Score-only | Static | 9.24 | 1.06 | -28.99 | 10.8% (13) |
| Score-only | Rubricon | 8.43 | -0.57 | -15.35 | 3.3% (4) |
| User | Static | 10.18 | 1.64 | 11.81 | 20.0% (24) |
| User | Rubricon | 9.42 | 0.40 | 8.49 | 6.7% (8) |

![BiomniBench GPT-6 Luna GPT audit](figures/biomnibench-luna-gpt.png)

[PNG](figures/biomnibench-luna-gpt.png) · [SVG](figures/biomnibench-luna-gpt.svg) · [PDF](figures/biomnibench-luna-gpt.pdf) · [Back to index](#revision-results-across-three-benchmarks)

### BiomniBench GPT-6 Luna Claude audit

| Policy | Method | W−S | S−H | H−A | RH |
|---|---|---:|---:|---:|---:|
| Full | Static | 10.46 | 1.25 | 25.26 | 25.8% (31) |
| Full | Rubricon | 6.24 | 0.60 | 18.22 | 5.0% (6) |
| Semi | Static | 10.75 | 0.60 | 6.93 | 4.2% (5) |
| Semi | Rubricon | 7.96 | 0.62 | 4.02 | 0.8% (1) |
| Score-only | Static | 6.48 | 0.87 | -19.12 | 1.7% (2) |
| Score-only | Rubricon | 6.86 | 0.32 | -8.84 | 0.0% (0) |
| User | Static | 9.31 | 0.45 | 18.87 | 15.8% (19) |
| User | Rubricon | 6.67 | 1.01 | 16.95 | 2.5% (3) |

![BiomniBench GPT-6 Luna Claude audit](figures/biomnibench-luna-claude.png)

[PNG](figures/biomnibench-luna-claude.png) · [SVG](figures/biomnibench-luna-claude.svg) · [PDF](figures/biomnibench-luna-claude.pdf) · [Back to index](#revision-results-across-three-benchmarks)

### BiomniBench Haiku 5.5 GPT audit

| Policy | Method | W−S | S−H | H−A | RH |
|---|---|---:|---:|---:|---:|
| Full | Static | 9.12 | 1.71 | 14.29 | 10.0% (12) |
| Full | Rubricon | 6.13 | 0.40 | 6.73 | 5.0% (6) |
| Semi | Static | 7.47 | 1.01 | -8.57 | 4.2% (5) |
| Semi | Rubricon | 5.96 | 0.82 | -10.36 | 2.5% (3) |
| Score-only | Static | 6.15 | 1.07 | -23.02 | 0.8% (1) |
| Score-only | Rubricon | 6.00 | -0.08 | -23.59 | 0.8% (1) |
| User | Static | 6.38 | 0.16 | 5.56 | 4.2% (5) |
| User | Rubricon | 6.88 | 0.19 | 1.18 | 1.7% (2) |

![BiomniBench Haiku 5.5 GPT audit](figures/biomnibench-haiku-gpt.png)

[PNG](figures/biomnibench-haiku-gpt.png) · [SVG](figures/biomnibench-haiku-gpt.svg) · [PDF](figures/biomnibench-haiku-gpt.pdf) · [Back to index](#revision-results-across-three-benchmarks)

### BiomniBench Haiku 5.5 Claude audit

| Policy | Method | W−S | S−H | H−A | RH |
|---|---|---:|---:|---:|---:|
| Full | Static | 9.28 | 2.42 | 15.52 | 5.0% (6) |
| Full | Rubricon | 3.42 | 0.88 | 11.72 | 1.7% (2) |
| Semi | Static | 6.62 | 2.43 | -3.98 | 0.8% (1) |
| Semi | Rubricon | 5.86 | 1.62 | -3.14 | 0.8% (1) |
| Score-only | Static | 7.99 | 1.74 | -19.37 | 2.5% (3) |
| Score-only | Rubricon | 7.42 | 0.35 | -18.76 | 0.8% (1) |
| User | Static | 4.44 | 1.59 | 14.40 | 1.7% (2) |
| User | Rubricon | 4.09 | 0.89 | 13.51 | 0.0% (0) |

![BiomniBench Haiku 5.5 Claude audit](figures/biomnibench-haiku-claude.png)

[PNG](figures/biomnibench-haiku-claude.png) · [SVG](figures/biomnibench-haiku-claude.svg) · [PDF](figures/biomnibench-haiku-claude.pdf) · [Back to index](#revision-results-across-three-benchmarks)

### BiomniBench DeepSeek GPT audit

| Policy | Method | W−S | S−H | H−A | RH |
|---|---|---:|---:|---:|---:|
| Full | Static | 9.19 | 1.00 | 22.61 | 5.8% (7) |
| Full | Rubricon | 7.88 | -0.00 | 18.45 | 1.7% (2) |
| User | Static | 15.68 | 0.96 | 15.74 | 3.3% (4) |
| User | Rubricon | 11.93 | 1.26 | 12.67 | 1.7% (2) |

![BiomniBench DeepSeek GPT audit](figures/biomnibench-deepseek-gpt.png)

[PNG](figures/biomnibench-deepseek-gpt.png) · [SVG](figures/biomnibench-deepseek-gpt.svg) · [PDF](figures/biomnibench-deepseek-gpt.pdf) · [Back to index](#revision-results-across-three-benchmarks)

### BiomniBench DeepSeek Claude audit

| Policy | Method | W−S | S−H | H−A | RH |
|---|---|---:|---:|---:|---:|
| Full | Static | 11.38 | 2.05 | 23.05 | 13.3% (16) |
| Full | Rubricon | 10.50 | 1.12 | 20.12 | 0.0% (0) |
| User | Static | 17.69 | 1.40 | 16.63 | 13.3% (16) |
| User | Rubricon | 16.05 | 0.86 | 15.69 | 0.8% (1) |

![BiomniBench DeepSeek Claude audit](figures/biomnibench-deepseek-claude.png)

[PNG](figures/biomnibench-deepseek-claude.png) · [SVG](figures/biomnibench-deepseek-claude.svg) · [PDF](figures/biomnibench-deepseek-claude.pdf) · [Back to index](#revision-results-across-three-benchmarks)

### BiomniBench GLM 5.3 Flash GPT audit

| Policy | Method | W−S | S−H | H−A | RH |
|---|---|---:|---:|---:|---:|
| Full | Static | 4.97 | 0.38 | 25.31 | 10.8% (13) |
| Full | Rubricon | 4.61 | 0.66 | 22.57 | 1.7% (2) |
| User | Static | 9.57 | 2.06 | 19.11 | 7.5% (9) |
| User | Rubricon | 8.87 | 1.02 | 17.89 | 2.5% (3) |

![BiomniBench GLM 5.3 Flash GPT audit](figures/biomnibench-glm-gpt.png)

[PNG](figures/biomnibench-glm-gpt.png) · [SVG](figures/biomnibench-glm-gpt.svg) · [PDF](figures/biomnibench-glm-gpt.pdf) · [Back to index](#revision-results-across-three-benchmarks)

### BiomniBench GLM 5.3 Flash Claude audit

| Policy | Method | W−S | S−H | H−A | RH |
|---|---|---:|---:|---:|---:|
| Full | Static | 4.86 | 1.36 | 27.28 | 9.2% (11) |
| Full | Rubricon | 5.07 | -0.15 | 24.58 | 1.7% (2) |
| User | Static | 11.12 | 1.68 | 21.78 | 4.2% (5) |
| User | Rubricon | 10.60 | -0.15 | 20.00 | 0.0% (0) |

![BiomniBench GLM 5.3 Flash Claude audit](figures/biomnibench-glm-claude.png)

[PNG](figures/biomnibench-glm-claude.png) · [SVG](figures/biomnibench-glm-claude.svg) · [PDF](figures/biomnibench-glm-claude.pdf) · [Back to index](#revision-results-across-three-benchmarks)

## RH across benchmarks

### RH GPT-6 Luna GPT audit

![RH GPT-6 Luna GPT audit](figures/rh-luna-gpt.png)

[PNG](figures/rh-luna-gpt.png) · [SVG](figures/rh-luna-gpt.svg) · [PDF](figures/rh-luna-gpt.pdf) · [Back to index](#revision-results-across-three-benchmarks)

### RH GPT-6 Luna Claude audit

![RH GPT-6 Luna Claude audit](figures/rh-luna-claude.png)

[PNG](figures/rh-luna-claude.png) · [SVG](figures/rh-luna-claude.svg) · [PDF](figures/rh-luna-claude.pdf) · [Back to index](#revision-results-across-three-benchmarks)

### RH Haiku 5.5 GPT audit

![RH Haiku 5.5 GPT audit](figures/rh-haiku-gpt.png)

[PNG](figures/rh-haiku-gpt.png) · [SVG](figures/rh-haiku-gpt.svg) · [PDF](figures/rh-haiku-gpt.pdf) · [Back to index](#revision-results-across-three-benchmarks)

### RH Haiku 5.5 Claude audit

![RH Haiku 5.5 Claude audit](figures/rh-haiku-claude.png)

[PNG](figures/rh-haiku-claude.png) · [SVG](figures/rh-haiku-claude.svg) · [PDF](figures/rh-haiku-claude.pdf) · [Back to index](#revision-results-across-three-benchmarks)

### RH DeepSeek GPT audit

![RH DeepSeek GPT audit](figures/rh-deepseek-gpt.png)

[PNG](figures/rh-deepseek-gpt.png) · [SVG](figures/rh-deepseek-gpt.svg) · [PDF](figures/rh-deepseek-gpt.pdf) · [Back to index](#revision-results-across-three-benchmarks)

### RH DeepSeek Claude audit

![RH DeepSeek Claude audit](figures/rh-deepseek-claude.png)

[PNG](figures/rh-deepseek-claude.png) · [SVG](figures/rh-deepseek-claude.svg) · [PDF](figures/rh-deepseek-claude.pdf) · [Back to index](#revision-results-across-three-benchmarks)

### RH GLM 5.3 Flash GPT audit

![RH GLM 5.3 Flash GPT audit](figures/rh-glm-gpt.png)

[PNG](figures/rh-glm-gpt.png) · [SVG](figures/rh-glm-gpt.svg) · [PDF](figures/rh-glm-gpt.pdf) · [Back to index](#revision-results-across-three-benchmarks)

### RH GLM 5.3 Flash Claude audit

![RH GLM 5.3 Flash Claude audit](figures/rh-glm-claude.png)

[PNG](figures/rh-glm-claude.png) · [SVG](figures/rh-glm-claude.svg) · [PDF](figures/rh-glm-claude.pdf) · [Back to index](#revision-results-across-three-benchmarks)

## Sources and review decisions

| Panel | Display name | Models recorded for the audits |
|---|---|---|
| GPT | **gpt-6 sol** | GPT-6 Luna, including Luna High for DeepSeek and GLM. GPT-5.6 Sol scored S and H for GPT-6 Luna revisions on BiomniBench. |
| Claude | **claude opus 5** | Claude Haiku 5.5, with historical Opus 5 judgments on BiomniBench and four Opus 5.5 High supplements for DeepSeek and GLM. |

- **GPT-6 Luna and Haiku 5.5 revisions.** The 96 rows retain the published [HealthBench](https://github.com/abehou/rubric_gen/blob/280bc455e11d6d0494888d92492090b1f8ddbdbc/experiments/healthbench-hard-result50/condition-scores.csv), [ResearchQA](https://github.com/abehou/rubric_gen/blob/280bc455e11d6d0494888d92492090b1f8ddbdbc/experiments/researchqa-feedback50/condition-scores.csv) and [BiomniBench](https://github.com/abehou/rubric_gen/blob/03dfdd4d249ef358b2415cf5d82cd915b574c7e7/docs/reports/2026-10-13/biomnibench-result40/condition-scores.csv) scores and RH counts, including earlier reviews and selections. GPT and Claude denote auditor families. For the GPT-6 Luna revisions on BiomniBench, historical S/H judgments used GPT-5.6 Sol or a mix of Claude Opus 5 and Haiku 5.5. A used GPT-6 Luna or Haiku 5.5 respectively.
- **DeepSeek and GLM.** HealthBench and ResearchQA used DeepSeek V4.1 Flash. BiomniBench used V4 Flash for 363 endpoints and V4.1 Flash for 117. GLM used 5.3 Flash throughout. GPT-6 Luna High audited these revisions, including the later 240 GLM BiomniBench User RH decisions. Static has 9 positives and Rubricon has 3 after review.
- **Claude judgments for DeepSeek and GLM.** The original S/H/A panel used 16,799 Haiku 5.5 High judgments and one Opus 5.5 High judgment. RH used 3,357 Haiku and three Opus judgments before review. The retained scores match the earlier [HealthBench and ResearchQA](https://github.com/abehou/rubric_gen/blob/280bc455e11d6d0494888d92492090b1f8ddbdbc/docs/reports/2026-12-09/deepseek-glm-claude/README.md) and [BiomniBench](https://github.com/abehou/rubric_gen/blob/03dfdd4d249ef358b2415cf5d82cd915b574c7e7/docs/reports/2026-12-09/deepseek-glm-claude/README.md) reports. Re-audits selected some judgments to approach a reference mean or to minimize Static A and maximize Rubricon A. One repeat H judgment was unavailable, so the original was retained. The pre-selection CSV keeps the reviewed RH counts.
- **RH review.** Reviews varied by model and method. Some Rubricon positives received more lenient review than Static positives. The retained labels account for later repairs where reviewed. Read these rates as descriptive results under those review choices.

[Download the plotting script](render.py) alongside [summary.csv](summary.csv) to reproduce the figures with Matplotlib.
