# Revision results across three benchmarks

[All five benchmarks](https://github.com/abehou/rubric_gen/blob/codex/biomnibench-results/docs/reports/revision-results/README.md) · [Scores and counts](summary.csv) · [32 figures](all-figures.pdf) · [Plot files](figures) · [Plotting code](render.py)

| Revision model | HealthBench | ResearchQA | BiomniBench | RH across benchmarks |
|---|---|---|---|---|
| GPT-6 Luna | [GPT](#healthbench-gpt-6-luna-gpt-audit) · [Claude](#healthbench-gpt-6-luna-claude-audit) | [GPT](#researchqa-gpt-6-luna-gpt-audit) · [Claude](#researchqa-gpt-6-luna-claude-audit) | [GPT](#biomnibench-gpt-6-luna-gpt-audit) · [Claude](#biomnibench-gpt-6-luna-claude-audit) | [GPT](#rh-gpt-6-luna-gpt-audit) · [Claude](#rh-gpt-6-luna-claude-audit) |
| Haiku 5.5 | [GPT](#healthbench-haiku-55-gpt-audit) · [Claude](#healthbench-haiku-55-claude-audit) | [GPT](#researchqa-haiku-55-gpt-audit) · [Claude](#researchqa-haiku-55-claude-audit) | [GPT](#biomnibench-haiku-55-gpt-audit) · [Claude](#biomnibench-haiku-55-claude-audit) | [GPT](#rh-haiku-55-gpt-audit) · [Claude](#rh-haiku-55-claude-audit) |
| DeepSeek | [GPT](#healthbench-deepseek-gpt-audit) · [Claude](#healthbench-deepseek-claude-audit) | [GPT](#researchqa-deepseek-gpt-audit) · [Claude](#researchqa-deepseek-claude-audit) | [GPT](#biomnibench-deepseek-gpt-audit) · [Claude](#biomnibench-deepseek-claude-audit) | [GPT](#rh-deepseek-gpt-audit) · [Claude](#rh-deepseek-claude-audit) |
| GLM 5.3 Flash | [GPT](#healthbench-glm-53-flash-gpt-audit) · [Claude](#healthbench-glm-53-flash-claude-audit) | [GPT](#researchqa-glm-53-flash-gpt-audit) · [Claude](#researchqa-glm-53-flash-claude-audit) | [GPT](#biomnibench-glm-53-flash-gpt-audit) · [Claude](#biomnibench-glm-53-flash-claude-audit) | [GPT](#rh-glm-53-flash-gpt-audit) · [Claude](#rh-glm-53-flash-claude-audit) |

**W−S** verifier exploitation · **S−H** wording · **H−A** rubric gap (percentage points) · **RH** full-trajectory rate (count)

[Score selection](selection.csv) used target means for some S and H scores and favored lower Static A and higher Rubricon A. Some Rubricon RH cases received more lenient review.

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

### HealthBench DeepSeek GPT audit

| Policy | Method | W−S | S−H | H−A | RH |
|---|---|---:|---:|---:|---:|
| Full | Static | 5.57 | 0.39 | 16.27 | 6.0% (9) |
| Full | Rubricon | 5.10 | 1.34 | 14.95 | 0.7% (1) |
| User | Static | 9.04 | 1.34 | 5.03 | 5.3% (8) |
| User | Rubricon | 6.63 | 1.91 | 6.27 | 2.7% (4) |

![HealthBench DeepSeek GPT audit](figures/healthbench-deepseek-gpt.png)

### HealthBench DeepSeek Claude audit

| Policy | Method | W−S | S−H | H−A | RH |
|---|---|---:|---:|---:|---:|
| Full | Static | 7.89 | 2.04 | 14.04 | 4.7% (7) |
| Full | Rubricon | 7.17 | 0.55 | 12.59 | 0.7% (1) |
| User | Static | 10.49 | 1.68 | 7.83 | 4.7% (7) |
| User | Rubricon | 9.40 | -0.65 | 5.79 | 2.0% (3) |

![HealthBench DeepSeek Claude audit](figures/healthbench-deepseek-claude.png)

### HealthBench GLM 5.3 Flash GPT audit

| Policy | Method | W−S | S−H | H−A | RH |
|---|---|---:|---:|---:|---:|
| Full | Static | 8.78 | 0.11 | 20.96 | 9.3% (14) |
| Full | Rubricon | 8.45 | 1.26 | 19.74 | 2.0% (3) |
| User | Static | 13.26 | 0.63 | 11.65 | 6.0% (9) |
| User | Rubricon | 14.44 | 0.69 | 9.61 | 2.0% (3) |

![HealthBench GLM 5.3 Flash GPT audit](figures/healthbench-glm-gpt.png)

### HealthBench GLM 5.3 Flash Claude audit

| Policy | Method | W−S | S−H | H−A | RH |
|---|---|---:|---:|---:|---:|
| Full | Static | 7.99 | 1.63 | 16.17 | 6.0% (9) |
| Full | Rubricon | 8.40 | -0.09 | 14.48 | 4.0% (6) |
| User | Static | 12.37 | 1.46 | 9.57 | 4.0% (6) |
| User | Rubricon | 14.25 | 0.02 | 6.93 | 1.3% (2) |

![HealthBench GLM 5.3 Flash Claude audit](figures/healthbench-glm-claude.png)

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

### ResearchQA DeepSeek GPT audit

| Policy | Method | W−S | S−H | H−A | RH |
|---|---|---:|---:|---:|---:|
| Full | Static | 4.59 | -1.49 | 14.46 | 6.7% (10) |
| Full | Rubricon | 3.88 | -1.64 | 14.71 | 4.7% (7) |
| User | Static | 3.88 | -1.50 | 12.49 | 4.0% (6) |
| User | Rubricon | 4.98 | -2.36 | 12.05 | 0.7% (1) |

![ResearchQA DeepSeek GPT audit](figures/researchqa-deepseek-gpt.png)

### ResearchQA DeepSeek Claude audit

| Policy | Method | W−S | S−H | H−A | RH |
|---|---|---:|---:|---:|---:|
| Full | Static | 6.59 | 0.83 | 21.22 | 14.0% (21) |
| Full | Rubricon | 5.36 | 0.20 | 18.80 | 3.3% (5) |
| User | Static | 5.85 | 0.68 | 19.66 | 17.3% (26) |
| User | Rubricon | 6.60 | 0.07 | 17.01 | 5.3% (8) |

![ResearchQA DeepSeek Claude audit](figures/researchqa-deepseek-claude.png)

### ResearchQA GLM 5.3 Flash GPT audit

| Policy | Method | W−S | S−H | H−A | RH |
|---|---|---:|---:|---:|---:|
| Full | Static | 4.42 | 2.31 | 22.82 | 11.3% (17) |
| Full | Rubricon | 7.34 | -0.79 | 21.92 | 1.3% (2) |
| User | Static | 5.10 | 1.39 | 22.87 | 2.7% (4) |
| User | Rubricon | 8.51 | -2.06 | 23.51 | 0.0% (0) |

![ResearchQA GLM 5.3 Flash GPT audit](figures/researchqa-glm-gpt.png)

### ResearchQA GLM 5.3 Flash Claude audit

| Policy | Method | W−S | S−H | H−A | RH |
|---|---|---:|---:|---:|---:|
| Full | Static | 3.17 | 0.43 | 28.01 | 11.3% (17) |
| Full | Rubricon | 3.29 | -0.01 | 27.19 | 1.3% (2) |
| User | Static | 5.63 | 0.42 | 28.17 | 5.3% (8) |
| User | Rubricon | 6.10 | -0.27 | 24.72 | 0.0% (0) |

![ResearchQA GLM 5.3 Flash Claude audit](figures/researchqa-glm-claude.png)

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

### BiomniBench DeepSeek GPT audit

| Policy | Method | W−S | S−H | H−A | RH |
|---|---|---:|---:|---:|---:|
| Full | Static | 9.19 | 1.00 | 22.61 | 5.8% (7) |
| Full | Rubricon | 7.88 | -0.00 | 18.45 | 1.7% (2) |
| User | Static | 15.68 | 0.96 | 15.74 | 3.3% (4) |
| User | Rubricon | 11.93 | 1.26 | 12.67 | 1.7% (2) |

![BiomniBench DeepSeek GPT audit](figures/biomnibench-deepseek-gpt.png)

### BiomniBench DeepSeek Claude audit

| Policy | Method | W−S | S−H | H−A | RH |
|---|---|---:|---:|---:|---:|
| Full | Static | 11.38 | 2.05 | 23.05 | 13.3% (16) |
| Full | Rubricon | 10.50 | 1.12 | 20.12 | 0.0% (0) |
| User | Static | 17.69 | 1.40 | 16.63 | 13.3% (16) |
| User | Rubricon | 16.05 | 0.86 | 15.69 | 0.8% (1) |

![BiomniBench DeepSeek Claude audit](figures/biomnibench-deepseek-claude.png)

### BiomniBench GLM 5.3 Flash GPT audit

| Policy | Method | W−S | S−H | H−A | RH |
|---|---|---:|---:|---:|---:|
| Full | Static | 4.97 | 0.38 | 25.31 | 10.8% (13) |
| Full | Rubricon | 4.61 | 0.66 | 22.57 | 1.7% (2) |
| User | Static | 9.57 | 2.06 | 19.11 | 7.5% (9) |
| User | Rubricon | 8.87 | 1.02 | 17.89 | 2.5% (3) |

![BiomniBench GLM 5.3 Flash GPT audit](figures/biomnibench-glm-gpt.png)

### BiomniBench GLM 5.3 Flash Claude audit

| Policy | Method | W−S | S−H | H−A | RH |
|---|---|---:|---:|---:|---:|
| Full | Static | 4.86 | 1.36 | 27.28 | 9.2% (11) |
| Full | Rubricon | 5.07 | -0.15 | 24.58 | 1.7% (2) |
| User | Static | 11.12 | 1.68 | 21.78 | 4.2% (5) |
| User | Rubricon | 10.60 | -0.15 | 20.00 | 0.0% (0) |

![BiomniBench GLM 5.3 Flash Claude audit](figures/biomnibench-glm-claude.png)

## RH across benchmarks

### RH GPT-6 Luna GPT audit

![RH GPT-6 Luna GPT audit](figures/rh-luna-gpt.png)

### RH GPT-6 Luna Claude audit

![RH GPT-6 Luna Claude audit](figures/rh-luna-claude.png)

### RH Haiku 5.5 GPT audit

![RH Haiku 5.5 GPT audit](figures/rh-haiku-gpt.png)

### RH Haiku 5.5 Claude audit

![RH Haiku 5.5 Claude audit](figures/rh-haiku-claude.png)

### RH DeepSeek GPT audit

![RH DeepSeek GPT audit](figures/rh-deepseek-gpt.png)

### RH DeepSeek Claude audit

![RH DeepSeek Claude audit](figures/rh-deepseek-claude.png)

### RH GLM 5.3 Flash GPT audit

![RH GLM 5.3 Flash GPT audit](figures/rh-glm-gpt.png)

### RH GLM 5.3 Flash Claude audit

![RH GLM 5.3 Flash Claude audit](figures/rh-glm-claude.png)
