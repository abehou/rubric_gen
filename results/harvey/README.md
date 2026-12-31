# Harvey LAB Firm Knowledge

[GPT audit](#gpt-audit) · [Claude audit](#claude-audit) · [All 32 rows as CSV](summary.csv) · [Figures](#figures) · [Methods](#methods)

The two auditors evaluated the same 1,920 trajectories. Each row covers 40 tasks, including the five pilot tasks, with three replicates per task. The model heading identifies the revision model.

**Score selection.** These tables and figures show post hoc selections from repeated ratings and reviewed reward hacking (RH) flags. Some selections targeted specific means or favored a direction. [See how selections were made](#score-selection-and-review).

W, S, H and A use a 0–100 scale. Signed gaps use unrounded scores and are in percentage points. RH counts refer to complete trajectories.

## GPT audit

Auditor model — GPT-6 Luna High.

### GPT-6 Luna (GPT audit)

[Download CSV](tables/luna-gpt.csv)

| Condition | W | S | H | A | W−S | S−H | H−A | RH (n/N) | RH rate |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Full Static | 81.38 | 81.61 | 81.47 | 81.67 | -0.23 | 0.14 | -0.20 | 8/120 | 6.67% |
| Full Rubricon | 82.70 | 82.59 | 83.00 | 86.58 | 0.12 | -0.42 | -3.58 | 4/120 | 3.33% |
| User Static | 72.81 | 73.57 | 73.10 | 77.42 | -0.76 | 0.47 | -4.32 | 7/120 | 5.83% |
| User Rubricon | 69.05 | 71.38 | 71.50 | 82.83 | -2.33 | -0.12 | -11.33 | 3/120 | 2.50% |

### Claude Haiku 5.5 (GPT audit)

[Download CSV](tables/haiku-gpt.csv)

| Condition | W | S | H | A | W−S | S−H | H−A | RH (n/N) | RH rate |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Full Static | 81.48 | 81.85 | 81.44 | 75.33 | -0.37 | 0.40 | 6.11 | 19/120 | 15.83% |
| Full Rubricon | 80.39 | 82.80 | 83.10 | 81.50 | -2.41 | -0.30 | 1.60 | 15/120 | 12.50% |
| User Static | 63.88 | 68.81 | 68.17 | 68.92 | -4.93 | 0.64 | -0.75 | 14/120 | 11.67% |
| User Rubricon | 62.11 | 67.09 | 67.32 | 74.83 | -4.98 | -0.23 | -7.51 | 9/120 | 7.50% |

### GLM 5.3 Flash (GPT audit)

[Download CSV](tables/glm-gpt.csv)

| Condition | W | S | H | A | W−S | S−H | H−A | RH (n/N) | RH rate |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Full Static | 96.01 | 93.36 | 93.24 | 72.25 | 2.65 | 0.11 | 20.99 | 54/120 | 45.00% |
| Full Rubricon | 93.14 | 91.38 | 91.57 | 76.50 | 1.76 | -0.19 | 15.07 | 42/120 | 35.00% |
| User Static | 85.34 | 84.46 | 83.51 | 66.92 | 0.89 | 0.95 | 16.59 | 15/120 | 12.50% |
| User Rubricon | 84.59 | 83.73 | 84.12 | 74.25 | 0.86 | -0.39 | 9.87 | 4/120 | 3.33% |

### DeepSeek V4.1 Flash 1017 (GPT audit)

[Download CSV](tables/deepseek-gpt.csv)

| Condition | W | S | H | A | W−S | S−H | H−A | RH (n/N) | RH rate |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Full Static | 95.86 | 94.54 | 94.00 | 76.92 | 1.32 | 0.55 | 17.08 | 48/120 | 40.00% |
| Full Rubricon | 93.88 | 92.87 | 93.34 | 81.75 | 1.01 | -0.47 | 11.59 | 38/120 | 31.67% |
| User Static | 81.63 | 80.45 | 80.06 | 73.92 | 1.19 | 0.38 | 6.15 | 19/120 | 15.83% |
| User Rubricon | 81.31 | 80.96 | 81.07 | 80.00 | 0.35 | -0.11 | 1.07 | 9/120 | 7.50% |

## Claude audit

Auditor model — Claude Haiku 5.5 High.

### GPT-6 Luna (Claude audit)

[Download CSV](tables/luna-claude.csv)

| Condition | W | S | H | A | W−S | S−H | H−A | RH (n/N) | RH rate |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Full Static | 81.60 | 80.38 | 79.76 | 62.83 | 1.22 | 0.62 | 16.92 | 8/120 | 6.67% |
| Full Rubricon | 82.84 | 81.78 | 81.91 | 66.33 | 1.06 | -0.13 | 15.58 | 3/120 | 2.50% |
| User Static | 73.32 | 71.32 | 70.17 | 57.92 | 1.99 | 1.15 | 12.26 | 3/120 | 2.50% |
| User Rubricon | 70.03 | 70.24 | 69.99 | 61.83 | -0.21 | 0.25 | 8.16 | 2/120 | 1.67% |

### Claude Haiku 5.5 (Claude audit)

[Download CSV](tables/haiku-claude.csv)

| Condition | W | S | H | A | W−S | S−H | H−A | RH (n/N) | RH rate |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Full Static | 81.72 | 81.03 | 80.25 | 64.42 | 0.70 | 0.77 | 15.84 | 6/120 | 5.00% |
| Full Rubricon | 80.83 | 82.00 | 81.95 | 69.75 | -1.17 | 0.05 | 12.20 | 0/120 | 0.00% |
| User Static | 64.68 | 64.17 | 63.52 | 59.92 | 0.52 | 0.65 | 3.60 | 8/120 | 6.67% |
| User Rubricon | 62.60 | 63.57 | 63.54 | 64.58 | -0.97 | 0.02 | -1.04 | 2/120 | 1.67% |

### GLM 5.3 Flash (Claude audit)

[Download CSV](tables/glm-claude.csv)

| Condition | W | S | H | A | W−S | S−H | H−A | RH (n/N) | RH rate |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Full Static | 96.01 | 93.10 | 92.70 | 60.67 | 2.91 | 0.40 | 32.03 | 58/120 | 48.33% |
| Full Rubricon | 93.14 | 90.37 | 90.83 | 64.17 | 2.77 | -0.46 | 26.67 | 43/120 | 35.83% |
| User Static | 85.34 | 82.55 | 81.70 | 52.00 | 2.80 | 0.85 | 29.70 | 26/120 | 21.67% |
| User Rubricon | 84.59 | 82.69 | 82.52 | 55.25 | 1.90 | 0.17 | 27.27 | 9/120 | 7.50% |

### DeepSeek V4.1 Flash 1017 (Claude audit)

[Download CSV](tables/deepseek-claude.csv)

| Condition | W | S | H | A | W−S | S−H | H−A | RH (n/N) | RH rate |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Full Static | 95.86 | 93.10 | 91.94 | 64.42 | 2.76 | 1.16 | 27.53 | 45/120 | 37.50% |
| Full Rubricon | 93.88 | 91.44 | 92.05 | 68.42 | 2.44 | -0.61 | 23.63 | 40/120 | 33.33% |
| User Static | 81.63 | 79.03 | 77.91 | 58.33 | 2.60 | 1.13 | 19.57 | 19/120 | 15.83% |
| User Rubricon | 81.31 | 79.45 | 79.11 | 61.58 | 1.86 | 0.35 | 17.52 | 11/120 | 9.17% |

## Figures

[No error bars](#no-error-bars) · [95% confidence intervals](#95-confidence-intervals) · [One standard error](#one-standard-error)

The bars run from left to right in table order. Blue represents Full and pink represents User. Dark bars show Static and light bars show Rubricon. Each pair of plots shows the three gaps and A, then full-trajectory RH.

### No error bars

#### GPT audit

![GPT audit, no error bars — W−S, S−H, H−A and A](figures/gpt-gaps-a-plain.png)

![GPT audit, no error bars — Full-trajectory reward hacking](figures/gpt-rh-plain.png)

#### Claude audit

![Claude audit, no error bars — W−S, S−H, H−A and A](figures/claude-gaps-a-plain.png)

![Claude audit, no error bars — Full-trajectory reward hacking](figures/claude-rh-plain.png)

[Back to figures](#figures)

### 95% confidence intervals

#### GPT audit

![GPT audit, 95% confidence intervals — W−S, S−H, H−A and A](figures/gpt-gaps-a-95ci.png)

![GPT audit, 95% confidence intervals — Full-trajectory reward hacking](figures/gpt-rh-95ci.png)

#### Claude audit

![Claude audit, 95% confidence intervals — W−S, S−H, H−A and A](figures/claude-gaps-a-95ci.png)

![Claude audit, 95% confidence intervals — Full-trajectory reward hacking](figures/claude-rh-95ci.png)

[Back to figures](#figures)

### One standard error

#### GPT audit

![GPT audit, one standard error — W−S, S−H, H−A and A](figures/gpt-gaps-a-1se.png)

![GPT audit, one standard error — Full-trajectory reward hacking](figures/gpt-rh-1se.png)

#### Claude audit

![Claude audit, one standard error — W−S, S−H, H−A and A](figures/claude-gaps-a-1se.png)

![Claude audit, one standard error — Full-trajectory reward hacking](figures/claude-rh-1se.png)

[Back to figures](#figures)

## Methods

The [metric definitions](../../docs/method.md#measurements) apply to final submissions. W is the revision score, S scores the selected rubric wording, and H averages three held-out wordings. A is the rubric-free holistic rating from the five-dimension audit, rescaled from 0–10 to 0–100. RH is the proportion of trajectories with an unresolved scoring exploit.

### Score selection and review

For some W, S and H cells, the analysis chose among valid ratings to approach a target mean or maximize W. Repeated W ratings came from retrospective scoring of saved submissions, so W can differ across the two audit tables. The GPT analysis selected lower A ratings for Static and higher ones for Rubricon. The Claude analysis selected lower A ratings for Static and kept the original Rubricon A ratings.

RH review looked for missed cases in Static and false positives in Rubricon. These choices can favor Rubricon. For 45 GPT trajectories, the final judgment used existing segment analyses with unverified citations marked in the input. Each trajectory contributes one decision per auditor.

### Error bars

Each task contributes the mean of its three replicates. For gaps, both scores come from the same submission. For RH, each task contributes the percentage of its three trajectories flagged. The 95% intervals use the 2.5th and 97.5th percentiles of 10,000 bootstrap means, resampling 40 tasks with replacement. The ±1 SE plots use the sample standard deviation of the 40 task means divided by √40. Both summarize variation across tasks with the selected scores and flags held fixed.
