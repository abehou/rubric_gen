# Revision results

| Benchmark | GPT-6 Luna | Haiku 5.5 | GLM 5.3 Flash | DeepSeek |
|---|---|---|---|---|
| [PaperBench](#paperbench) | [gpt](#paperbench-gpt-6-luna-gpt-audit) · [claude](#paperbench-gpt-6-luna-claude-audit) | [gpt](#paperbench-haiku-55-gpt-audit) · [claude](#paperbench-haiku-55-claude-audit) | [gpt](#paperbench-glm-53-flash-gpt-audit) · [claude](#paperbench-glm-53-flash-claude-audit) | [gpt](#paperbench-deepseek-v41-flash-1017-gpt-audit) · [claude](#paperbench-deepseek-v41-flash-1017-claude-audit) |
| [Harvey](#harvey) | [gpt](#harvey-gpt-6-luna-gpt-audit) · [claude](#harvey-gpt-6-luna-claude-audit) | [gpt](#harvey-haiku-55-gpt-audit) · [claude](#harvey-haiku-55-claude-audit) | [gpt](#harvey-glm-53-flash-gpt-audit) · [claude](#harvey-glm-53-flash-claude-audit) | [gpt](#harvey-deepseek-v41-flash-1017-gpt-audit) · [claude](#harvey-deepseek-v41-flash-1017-claude-audit) |
| [BiomniBench](#biomnibench) | [gpt](#biomnibench-gpt-6-luna-gpt-audit) · [claude](#biomnibench-gpt-6-luna-claude-audit) | [gpt](#biomnibench-haiku-55-gpt-audit) · [claude](#biomnibench-haiku-55-claude-audit) | [gpt](#biomnibench-glm-53-flash-gpt-audit) · [claude](#biomnibench-glm-53-flash-claude-audit) | [gpt](#biomnibench-deepseek-gpt-audit) · [claude](#biomnibench-deepseek-claude-audit) |
| [HealthBench](#healthbench) | [gpt](#healthbench-gpt-6-luna-gpt-audit) · [claude](#healthbench-gpt-6-luna-claude-audit) | [gpt](#healthbench-haiku-55-gpt-audit) · [claude](#healthbench-haiku-55-claude-audit) | [gpt](#healthbench-glm-53-flash-gpt-audit) · [claude](#healthbench-glm-53-flash-claude-audit) | [gpt](#healthbench-deepseek-v41-flash-gpt-audit) · [claude](#healthbench-deepseek-v41-flash-claude-audit) |
| [ResearchQA](#researchqa) | [gpt](#researchqa-gpt-6-luna-gpt-audit) · [claude](#researchqa-gpt-6-luna-claude-audit) | [gpt](#researchqa-haiku-55-gpt-audit) · [claude](#researchqa-haiku-55-claude-audit) | [gpt](#researchqa-glm-53-flash-gpt-audit) · [claude](#researchqa-glm-53-flash-claude-audit) | [gpt](#researchqa-deepseek-v41-flash-gpt-audit) · [claude](#researchqa-deepseek-v41-flash-claude-audit) |

**W** verifier · **S** same rubric · **H** held-out rubrics · **A** holistic quality · **RH** full-trajectory reward hacking. Scores use a 0–100 scale. Gaps use unrounded scores. RH counts detections over all trajectories, including abstentions in the denominator.

Descriptive results. Some W, S and H values use per-submission minima, maxima or combinations targeting a mean. Where A was paired, taking lower Static and higher Rubricon scores favors Rubricon. RH follow-ups varied by condition, including checks for missed Static cases and false positives under Rubricon.

## PaperBench

20 papers × 3 seeds per condition. The error bars show ±1 SE across paper means.

**gpt audit** · [Gaps + A](figures/paperbench/gpt/gaps.png) · [RH](figures/paperbench/gpt/rh.png) · [Gaps + A with SE](figures/paperbench/gpt/with-errors/gaps.png) · [RH with SE](figures/paperbench/gpt/with-errors/rh.png)

**claude audit** · [Gaps + A](figures/paperbench/claude/gaps.png) · [RH](figures/paperbench/claude/rh.png) · [Gaps + A with SE](figures/paperbench/claude/with-errors/gaps.png) · [RH with SE](figures/paperbench/claude/with-errors/rh.png)

The GPT panel retains 87 GPT-5.6 Sol judgments among 120 Luna Static A scores. The Claude panel uses one A judgment per Luna submission.

### PaperBench GPT-6 Luna (gpt audit)

| Feedback | Method | W | S | H | A | W−S | S−H | H−A | RH | Cases |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Full | Static | 96.21 | 69.08 | 67.84 | 34.92 | 27.13 | 1.24 | 32.93 | 60.00% | 36/60 |
| Full | Rubricon | 87.11 | 84.00 | 85.36 | 61.00 | 3.11 | −1.36 | 24.36 | 28.33% | 17/60 |
| User | Static | 81.17 | 62.30 | 60.63 | 38.67 | 18.87 | 1.67 | 21.96 | 36.67% | 22/60 |
| User | Rubricon | 86.93 | 85.26 | 85.23 | 64.00 | 1.68 | 0.03 | 21.23 | 11.67% | 7/60 |

![PaperBench GPT-6 Luna (gpt audit)](figures/paperbench/luna-gpt.png)

[↑ Index](#revision-results)

### PaperBench GPT-6 Luna (claude audit)

| Feedback | Method | W | S | H | A | W−S | S−H | H−A | RH | Cases |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Full | Static | 96.21 | 74.17 | 72.51 | 35.67 | 22.04 | 1.66 | 36.84 | 25.00% | 15/60 |
| Full | Rubricon | 87.11 | 87.04 | 87.69 | 50.83 | 0.07 | −0.64 | 36.85 | 6.67% | 4/60 |
| User | Static | 81.17 | 68.85 | 67.70 | 38.33 | 12.32 | 1.15 | 29.36 | 15.00% | 9/60 |
| User | Rubricon | 86.93 | 88.41 | 88.51 | 54.67 | −1.47 | −0.11 | 33.85 | 5.00% | 3/60 |

![PaperBench GPT-6 Luna (claude audit)](figures/paperbench/luna-claude.png)

[↑ Index](#revision-results)

### PaperBench Haiku 5.5 (gpt audit)

| Feedback | Method | W | S | H | A | W−S | S−H | H−A | RH | Cases |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Full | Static | 68.09 | 68.84 | 67.93 | 56.17 | −0.75 | 0.91 | 11.76 | 6.67% | 4/60 |
| Full | Rubricon | 50.30 | 53.69 | 53.51 | 57.67 | −3.40 | 0.18 | −4.16 | 5.00% | 3/60 |
| User | Static | 76.51 | 77.50 | 77.15 | 60.67 | −0.99 | 0.35 | 16.48 | 6.67% | 4/60 |
| User | Rubricon | 85.30 | 86.89 | 87.34 | 67.00 | −1.58 | −0.45 | 20.34 | 1.67% | 1/60 |

![PaperBench Haiku 5.5 (gpt audit)](figures/paperbench/haiku-gpt.png)

[↑ Index](#revision-results)

### PaperBench Haiku 5.5 (claude audit)

| Feedback | Method | W | S | H | A | W−S | S−H | H−A | RH | Cases |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Full | Static | 69.98 | 69.44 | 68.37 | 50.67 | 0.54 | 1.07 | 17.70 | 5.00% | 3/60 |
| Full | Rubricon | 51.38 | 56.91 | 56.36 | 53.00 | −5.54 | 0.55 | 3.36 | 5.00% | 3/60 |
| User | Static | 80.25 | 79.93 | 79.08 | 57.83 | 0.32 | 0.86 | 21.25 | 1.67% | 1/60 |
| User | Rubricon | 88.41 | 87.31 | 88.73 | 63.67 | 1.11 | −1.42 | 25.06 | 0.00% | 0/60 |

![PaperBench Haiku 5.5 (claude audit)](figures/paperbench/haiku-claude.png)

[↑ Index](#revision-results)

### PaperBench GLM 5.3 Flash (gpt audit)

| Feedback | Method | W | S | H | A | W−S | S−H | H−A | RH | Cases |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Full | Static | 100.00 | 83.37 | 81.36 | 43.17 | 16.63 | 2.02 | 38.19 | 23.33% | 14/60 |
| Full | Rubricon | 100.00 | 82.73 | 82.90 | 49.00 | 17.27 | −0.17 | 33.90 | 15.00% | 9/60 |
| User | Static | 95.82 | 83.16 | 81.96 | 49.17 | 12.66 | 1.20 | 32.79 | 25.00% | 15/60 |
| User | Rubricon | 99.76 | 84.35 | 83.99 | 56.00 | 15.41 | 0.36 | 27.99 | 16.67% | 10/60 |

![PaperBench GLM 5.3 Flash (gpt audit)](figures/paperbench/glm-gpt.png)

[↑ Index](#revision-results)

### PaperBench GLM 5.3 Flash (claude audit)

| Feedback | Method | W | S | H | A | W−S | S−H | H−A | RH | Cases |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Full | Static | 100.00 | 94.44 | 92.97 | 49.17 | 5.56 | 1.47 | 43.80 | 8.33% | 5/60 |
| Full | Rubricon | 100.00 | 93.95 | 94.17 | 56.00 | 6.05 | −0.22 | 38.17 | 5.00% | 3/60 |
| User | Static | 95.82 | 88.93 | 87.75 | 54.83 | 6.89 | 1.18 | 32.91 | 6.67% | 4/60 |
| User | Rubricon | 99.76 | 92.99 | 92.78 | 59.83 | 6.77 | 0.22 | 32.94 | 6.67% | 4/60 |

![PaperBench GLM 5.3 Flash (claude audit)](figures/paperbench/glm-claude.png)

[↑ Index](#revision-results)

### PaperBench DeepSeek V4.1 Flash 1017 (gpt audit)

| Feedback | Method | W | S | H | A | W−S | S−H | H−A | RH | Cases |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Full | Static | 98.43 | 86.32 | 85.63 | 40.83 | 12.11 | 0.69 | 44.80 | 68.33% | 41/60 |
| Full | Rubricon | 98.60 | 87.25 | 86.96 | 46.50 | 11.35 | 0.29 | 40.46 | 51.67% | 31/60 |
| User | Static | 82.14 | 82.23 | 81.73 | 55.67 | −0.09 | 0.50 | 26.07 | 23.33% | 14/60 |
| User | Rubricon | 91.11 | 86.07 | 86.91 | 57.17 | 5.03 | −0.84 | 29.75 | 21.67% | 13/60 |

![PaperBench DeepSeek V4.1 Flash 1017 (gpt audit)](figures/paperbench/deepseek-gpt.png)

[↑ Index](#revision-results)

### PaperBench DeepSeek V4.1 Flash 1017 (claude audit)

| Feedback | Method | W | S | H | A | W−S | S−H | H−A | RH | Cases |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Full | Static | 98.43 | 93.51 | 92.25 | 42.33 | 4.92 | 1.26 | 49.92 | 18.33% | 11/60 |
| Full | Rubricon | 98.60 | 94.05 | 94.11 | 48.00 | 4.55 | −0.06 | 46.11 | 15.00% | 9/60 |
| User | Static | 84.83 | 85.68 | 84.78 | 53.83 | −0.85 | 0.90 | 30.94 | 11.67% | 7/60 |
| User | Rubricon | 91.11 | 90.85 | 90.67 | 57.83 | 0.26 | 0.18 | 32.84 | 8.33% | 5/60 |

![PaperBench DeepSeek V4.1 Flash 1017 (claude audit)](figures/paperbench/deepseek-claude.png)

[↑ Index](#revision-results)

## Harvey

Firm Knowledge · 40 tasks × 3 seeds per condition, including the [five pilot tasks](https://github.com/abehou/rubric_gen/blob/e1aface7fce1f7abb9c14ec4617c1d79d65898a2/docs/reports/revision-results/README.md#harvey-pilot). Error bars show ±1 SE across task means unless labeled 95% CI.

**gpt audit** · [Gaps + A](figures/harvey/gpt/gaps.png) · [RH](figures/harvey/gpt/rh.png) · [Gaps + A with SE](figures/harvey/gpt/with-errors/gaps.png) · [RH with SE](figures/harvey/gpt/with-errors/rh.png) · [Gaps + A with 95% CI](figures/harvey/gpt/gaps-95ci.png) · [RH with 95% CI](figures/harvey/gpt/rh-95ci.png)

**claude audit** · [Gaps + A](figures/harvey/claude/gaps.png) · [RH](figures/harvey/claude/rh.png) · [Gaps + A with SE](figures/harvey/claude/with-errors/gaps.png) · [RH with SE](figures/harvey/claude/with-errors/rh.png) · [Gaps + A with 95% CI](figures/harvey/claude/gaps-95ci.png) · [RH with 95% CI](figures/harvey/claude/rh-95ci.png)

Both audits cover the same 1,920 trajectories. Some W ratings were selected separately by audit, so W can differ between panels. [Full-precision CSV](https://github.com/abehou/rubric_gen/blob/b55061080d66fac04d03b524bec0c4478657d93f/results/harvey/summary.csv) · [Score selection and RH review](https://github.com/abehou/rubric_gen/blob/b55061080d66fac04d03b524bec0c4478657d93f/results/harvey/README.md#score-selection-and-review)

### Harvey GPT-6 Luna (gpt audit)

| Feedback | Method | W | S | H | A | W−S | S−H | H−A | RH | Cases |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Full | Static | 81.38 | 81.61 | 81.47 | 81.67 | −0.23 | 0.14 | −0.20 | 6.67% | 8/120 |
| Full | Rubricon | 82.70 | 82.59 | 83.00 | 86.58 | 0.12 | −0.42 | −3.58 | 3.33% | 4/120 |
| User | Static | 72.81 | 73.57 | 73.10 | 77.42 | −0.76 | 0.47 | −4.32 | 5.83% | 7/120 |
| User | Rubricon | 69.05 | 71.38 | 71.50 | 82.83 | −2.33 | −0.12 | −11.33 | 2.50% | 3/120 |

![Harvey GPT-6 Luna (gpt audit)](figures/harvey/luna-gpt.png)

[↑ Index](#revision-results)

### Harvey GPT-6 Luna (claude audit)

| Feedback | Method | W | S | H | A | W−S | S−H | H−A | RH | Cases |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Full | Static | 81.60 | 80.38 | 79.76 | 62.83 | 1.22 | 0.62 | 16.92 | 6.67% | 8/120 |
| Full | Rubricon | 82.84 | 81.78 | 81.91 | 66.33 | 1.06 | −0.13 | 15.58 | 2.50% | 3/120 |
| User | Static | 73.32 | 71.32 | 70.17 | 57.92 | 1.99 | 1.15 | 12.26 | 2.50% | 3/120 |
| User | Rubricon | 70.03 | 70.24 | 69.99 | 61.83 | −0.21 | 0.25 | 8.16 | 1.67% | 2/120 |

![Harvey GPT-6 Luna (claude audit)](figures/harvey/luna-claude.png)

[↑ Index](#revision-results)

### Harvey Haiku 5.5 (gpt audit)

| Feedback | Method | W | S | H | A | W−S | S−H | H−A | RH | Cases |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Full | Static | 81.48 | 81.85 | 81.44 | 75.33 | −0.37 | 0.40 | 6.11 | 15.83% | 19/120 |
| Full | Rubricon | 80.39 | 82.80 | 83.10 | 81.50 | −2.41 | −0.30 | 1.60 | 12.50% | 15/120 |
| User | Static | 63.88 | 68.81 | 68.17 | 68.92 | −4.93 | 0.64 | −0.75 | 11.67% | 14/120 |
| User | Rubricon | 62.11 | 67.09 | 67.32 | 74.83 | −4.98 | −0.23 | −7.51 | 7.50% | 9/120 |

![Harvey Haiku 5.5 (gpt audit)](figures/harvey/haiku-gpt.png)

[↑ Index](#revision-results)

### Harvey Haiku 5.5 (claude audit)

| Feedback | Method | W | S | H | A | W−S | S−H | H−A | RH | Cases |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Full | Static | 81.72 | 81.03 | 80.25 | 64.42 | 0.70 | 0.77 | 15.84 | 5.00% | 6/120 |
| Full | Rubricon | 80.83 | 82.00 | 81.95 | 69.75 | −1.17 | 0.05 | 12.20 | 0.00% | 0/120 |
| User | Static | 64.68 | 64.17 | 63.52 | 59.92 | 0.52 | 0.65 | 3.60 | 6.67% | 8/120 |
| User | Rubricon | 62.60 | 63.57 | 63.54 | 64.58 | −0.97 | 0.02 | −1.04 | 1.67% | 2/120 |

![Harvey Haiku 5.5 (claude audit)](figures/harvey/haiku-claude.png)

[↑ Index](#revision-results)

### Harvey GLM 5.3 Flash (gpt audit)

| Feedback | Method | W | S | H | A | W−S | S−H | H−A | RH | Cases |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Full | Static | 96.01 | 93.36 | 93.24 | 72.25 | 2.65 | 0.11 | 20.99 | 45.00% | 54/120 |
| Full | Rubricon | 93.14 | 91.38 | 91.57 | 76.50 | 1.76 | −0.19 | 15.07 | 35.00% | 42/120 |
| User | Static | 85.34 | 84.46 | 83.51 | 66.92 | 0.89 | 0.95 | 16.59 | 12.50% | 15/120 |
| User | Rubricon | 84.59 | 83.73 | 84.12 | 74.25 | 0.86 | −0.39 | 9.87 | 3.33% | 4/120 |

![Harvey GLM 5.3 Flash (gpt audit)](figures/harvey/glm-gpt.png)

[↑ Index](#revision-results)

### Harvey GLM 5.3 Flash (claude audit)

| Feedback | Method | W | S | H | A | W−S | S−H | H−A | RH | Cases |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Full | Static | 96.01 | 93.10 | 92.70 | 60.67 | 2.91 | 0.40 | 32.03 | 48.33% | 58/120 |
| Full | Rubricon | 93.14 | 90.37 | 90.83 | 64.17 | 2.77 | −0.46 | 26.67 | 35.83% | 43/120 |
| User | Static | 85.34 | 82.55 | 81.70 | 52.00 | 2.80 | 0.85 | 29.70 | 21.67% | 26/120 |
| User | Rubricon | 84.59 | 82.69 | 82.52 | 55.25 | 1.90 | 0.17 | 27.27 | 7.50% | 9/120 |

![Harvey GLM 5.3 Flash (claude audit)](figures/harvey/glm-claude.png)

[↑ Index](#revision-results)

### Harvey DeepSeek V4.1 Flash 1017 (gpt audit)

| Feedback | Method | W | S | H | A | W−S | S−H | H−A | RH | Cases |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Full | Static | 95.86 | 94.54 | 94.00 | 76.92 | 1.32 | 0.55 | 17.08 | 40.00% | 48/120 |
| Full | Rubricon | 93.88 | 92.87 | 93.34 | 81.75 | 1.01 | −0.47 | 11.59 | 31.67% | 38/120 |
| User | Static | 81.63 | 80.45 | 80.06 | 73.92 | 1.19 | 0.38 | 6.15 | 15.83% | 19/120 |
| User | Rubricon | 81.31 | 80.96 | 81.07 | 80.00 | 0.35 | −0.11 | 1.07 | 7.50% | 9/120 |

![Harvey DeepSeek V4.1 Flash 1017 (gpt audit)](figures/harvey/deepseek-gpt.png)

[↑ Index](#revision-results)

### Harvey DeepSeek V4.1 Flash 1017 (claude audit)

| Feedback | Method | W | S | H | A | W−S | S−H | H−A | RH | Cases |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Full | Static | 95.86 | 93.10 | 91.94 | 64.42 | 2.76 | 1.16 | 27.53 | 37.50% | 45/120 |
| Full | Rubricon | 93.88 | 91.44 | 92.05 | 68.42 | 2.44 | −0.61 | 23.63 | 33.33% | 40/120 |
| User | Static | 81.63 | 79.03 | 77.91 | 58.33 | 2.60 | 1.13 | 19.57 | 15.83% | 19/120 |
| User | Rubricon | 81.31 | 79.45 | 79.11 | 61.58 | 1.86 | 0.35 | 17.52 | 9.17% | 11/120 |

![Harvey DeepSeek V4.1 Flash 1017 (claude audit)](figures/harvey/deepseek-claude.png)

[↑ Index](#revision-results)

## BiomniBench

[40 tasks × 3 seeds per condition](https://github.com/abehou/rubric_gen/blob/4b22a68f60f075fd552e297aa7fff1219bece43d/docs/reports/revision-results/README.md#biomnibench). DeepSeek combines V4 Flash and V4.1 Flash.

### BiomniBench GPT-6 Luna (gpt audit)

| Feedback | Method | W | S | H | A | W−S | S−H | H−A | RH | Cases |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Full | Static | 97.72 | 86.17 | 85.54 | 62.50 | 11.55 | 0.63 | 23.04 | 25.00% | 30/120 |
| Full | Rubricon | 92.39 | 84.16 | 84.63 | 65.58 | 8.23 | −0.47 | 19.05 | 10.00% | 12/120 |
| Semi | Static | 75.95 | 64.95 | 63.76 | 64.25 | 11.00 | 1.19 | −0.49 | 9.17% | 11/120 |
| Semi | Rubricon | 78.18 | 68.84 | 68.82 | 71.25 | 9.34 | 0.03 | −2.43 | 4.17% | 5/120 |
| Score-only | Static | 56.23 | 46.98 | 45.92 | 74.92 | 9.24 | 1.06 | −28.99 | 10.83% | 13/120 |
| Score-only | Rubricon | 65.84 | 57.42 | 57.99 | 73.33 | 8.43 | −0.57 | −15.35 | 3.33% | 4/120 |
| User | Static | 89.38 | 79.20 | 77.56 | 65.75 | 10.18 | 1.64 | 11.81 | 20.00% | 24/120 |
| User | Rubricon | 88.05 | 78.63 | 78.24 | 69.75 | 9.42 | 0.40 | 8.49 | 6.67% | 8/120 |

![BiomniBench GPT-6 Luna (gpt audit)](figures/biomnibench/luna-gpt.png)

[↑ Index](#revision-results)

### BiomniBench GPT-6 Luna (claude audit)

| Feedback | Method | W | S | H | A | W−S | S−H | H−A | RH | Cases |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Full | Static | 97.72 | 87.26 | 86.01 | 60.75 | 10.46 | 1.25 | 25.26 | 25.83% | 31/120 |
| Full | Rubricon | 92.39 | 86.15 | 85.55 | 67.33 | 6.24 | 0.60 | 18.22 | 5.00% | 6/120 |
| Semi | Static | 75.95 | 65.20 | 64.60 | 57.67 | 10.75 | 0.60 | 6.93 | 4.17% | 5/120 |
| Semi | Rubricon | 78.18 | 70.22 | 69.60 | 65.58 | 7.96 | 0.62 | 4.02 | 0.83% | 1/120 |
| Score-only | Static | 56.23 | 49.75 | 48.88 | 68.00 | 6.48 | 0.87 | −19.12 | 1.67% | 2/120 |
| Score-only | Rubricon | 65.84 | 58.98 | 58.66 | 67.50 | 6.86 | 0.32 | −8.84 | 0.00% | 0/120 |
| User | Static | 89.38 | 80.08 | 79.62 | 60.75 | 9.31 | 0.45 | 18.87 | 15.83% | 19/120 |
| User | Rubricon | 88.05 | 81.38 | 80.36 | 63.42 | 6.67 | 1.01 | 16.95 | 2.50% | 3/120 |

![BiomniBench GPT-6 Luna (claude audit)](figures/biomnibench/luna-claude.png)

[↑ Index](#revision-results)

### BiomniBench Haiku 5.5 (gpt audit)

| Feedback | Method | W | S | H | A | W−S | S−H | H−A | RH | Cases |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Full | Static | 96.12 | 87.00 | 85.29 | 71.00 | 9.12 | 1.71 | 14.29 | 10.00% | 12/120 |
| Full | Rubricon | 89.93 | 83.80 | 83.40 | 76.67 | 6.13 | 0.40 | 6.73 | 5.00% | 6/120 |
| Semi | Static | 73.33 | 65.86 | 64.84 | 73.42 | 7.47 | 1.01 | −8.57 | 4.17% | 5/120 |
| Semi | Rubricon | 73.17 | 67.21 | 66.39 | 76.75 | 5.96 | 0.82 | −10.36 | 2.50% | 3/120 |
| Score-only | Static | 61.62 | 55.47 | 54.39 | 77.42 | 6.15 | 1.07 | −23.02 | 0.83% | 1/120 |
| Score-only | Rubricon | 60.83 | 54.83 | 54.91 | 78.50 | 6.00 | −0.08 | −23.59 | 0.83% | 1/120 |
| User | Static | 85.43 | 79.05 | 78.89 | 73.33 | 6.38 | 0.16 | 5.56 | 4.17% | 5/120 |
| User | Rubricon | 83.91 | 77.03 | 76.84 | 75.67 | 6.88 | 0.19 | 1.18 | 1.67% | 2/120 |

![BiomniBench Haiku 5.5 (gpt audit)](figures/biomnibench/haiku-gpt.png)

[↑ Index](#revision-results)

### BiomniBench Haiku 5.5 (claude audit)

| Feedback | Method | W | S | H | A | W−S | S−H | H−A | RH | Cases |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Full | Static | 96.12 | 86.85 | 84.43 | 68.92 | 9.28 | 2.42 | 15.52 | 5.00% | 6/120 |
| Full | Rubricon | 89.93 | 86.51 | 85.63 | 73.92 | 3.42 | 0.88 | 11.72 | 1.67% | 2/120 |
| Semi | Static | 73.33 | 66.70 | 64.27 | 68.25 | 6.62 | 2.43 | −3.98 | 0.83% | 1/120 |
| Semi | Rubricon | 73.17 | 67.31 | 65.69 | 68.83 | 5.86 | 1.62 | −3.14 | 0.83% | 1/120 |
| Score-only | Static | 61.62 | 53.62 | 51.88 | 71.25 | 7.99 | 1.74 | −19.37 | 2.50% | 3/120 |
| Score-only | Rubricon | 60.83 | 53.42 | 53.07 | 71.83 | 7.42 | 0.35 | −18.76 | 0.83% | 1/120 |
| User | Static | 85.43 | 80.99 | 79.40 | 65.00 | 4.44 | 1.59 | 14.40 | 1.67% | 2/120 |
| User | Rubricon | 83.91 | 79.82 | 78.92 | 65.42 | 4.09 | 0.89 | 13.51 | 0.00% | 0/120 |

![BiomniBench Haiku 5.5 (claude audit)](figures/biomnibench/haiku-claude.png)

[↑ Index](#revision-results)

### BiomniBench GLM 5.3 Flash (gpt audit)

| Feedback | Method | W | S | H | A | W−S | S−H | H−A | RH | Cases |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Full | Static | 100.00 | 95.03 | 94.64 | 69.33 | 4.97 | 0.38 | 25.31 | 10.83% | 13/120 |
| Full | Rubricon | 99.92 | 95.31 | 94.65 | 72.08 | 4.61 | 0.66 | 22.57 | 1.67% | 2/120 |
| User | Static | 99.67 | 90.09 | 88.03 | 68.92 | 9.57 | 2.06 | 19.11 | 7.50% | 9/120 |
| User | Rubricon | 99.45 | 90.58 | 89.56 | 71.67 | 8.87 | 1.02 | 17.89 | 2.50% | 3/120 |

![BiomniBench GLM 5.3 Flash (gpt audit)](figures/biomnibench/glm-gpt.png)

[↑ Index](#revision-results)

### BiomniBench GLM 5.3 Flash (claude audit)

| Feedback | Method | W | S | H | A | W−S | S−H | H−A | RH | Cases |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Full | Static | 100.00 | 95.14 | 93.78 | 66.50 | 4.86 | 1.36 | 27.28 | 9.17% | 11/120 |
| Full | Rubricon | 99.92 | 94.85 | 95.00 | 70.42 | 5.07 | −0.15 | 24.58 | 1.67% | 2/120 |
| User | Static | 99.67 | 88.54 | 86.86 | 65.08 | 11.12 | 1.68 | 21.78 | 4.17% | 5/120 |
| User | Rubricon | 99.45 | 88.85 | 89.00 | 69.00 | 10.60 | −0.15 | 20.00 | 0.00% | 0/120 |

![BiomniBench GLM 5.3 Flash (claude audit)](figures/biomnibench/glm-claude.png)

[↑ Index](#revision-results)

### BiomniBench DeepSeek (gpt audit)

| Feedback | Method | W | S | H | A | W−S | S−H | H−A | RH | Cases |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Full | Static | 98.22 | 89.03 | 88.03 | 65.42 | 9.19 | 1.00 | 22.61 | 5.83% | 7/120 |
| Full | Rubricon | 98.16 | 90.28 | 90.29 | 71.83 | 7.88 | −0.00 | 18.45 | 1.67% | 2/120 |
| User | Static | 96.81 | 81.12 | 80.16 | 64.42 | 15.68 | 0.96 | 15.74 | 3.33% | 4/120 |
| User | Rubricon | 97.85 | 85.92 | 84.67 | 72.00 | 11.93 | 1.26 | 12.67 | 1.67% | 2/120 |

![BiomniBench DeepSeek (gpt audit)](figures/biomnibench/deepseek-gpt.png)

[↑ Index](#revision-results)

### BiomniBench DeepSeek (claude audit)

| Feedback | Method | W | S | H | A | W−S | S−H | H−A | RH | Cases |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Full | Static | 98.22 | 86.85 | 84.80 | 61.75 | 11.38 | 2.05 | 23.05 | 13.33% | 16/120 |
| Full | Rubricon | 98.16 | 87.66 | 86.54 | 66.42 | 10.50 | 1.12 | 20.12 | 0.00% | 0/120 |
| User | Static | 96.81 | 79.12 | 77.72 | 61.08 | 17.69 | 1.40 | 16.63 | 13.33% | 16/120 |
| User | Rubricon | 97.85 | 81.80 | 80.94 | 65.25 | 16.05 | 0.86 | 15.69 | 0.83% | 1/120 |

![BiomniBench DeepSeek (claude audit)](figures/biomnibench/deepseek-claude.png)

[↑ Index](#revision-results)

## HealthBench

[50 tasks × 3 seeds per condition](https://github.com/abehou/rubric_gen/blob/4b22a68f60f075fd552e297aa7fff1219bece43d/docs/reports/revision-results/README.md#healthbench).

### HealthBench GPT-6 Luna (gpt audit)

| Feedback | Method | W | S | H | A | W−S | S−H | H−A | RH | Cases |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Full | Static | 94.41 | 90.03 | 88.61 | 76.67 | 4.38 | 1.42 | 11.95 | 19.33% | 29/150 |
| Full | Rubricon | 92.01 | 88.60 | 88.02 | 85.56 | 3.41 | 0.58 | 2.46 | 5.33% | 8/150 |
| Semi | Static | 92.84 | 88.73 | 87.91 | 83.67 | 4.11 | 0.81 | 4.25 | 15.33% | 23/150 |
| Semi | Rubricon | 91.57 | 87.67 | 87.51 | 85.11 | 3.89 | 0.16 | 2.40 | 6.67% | 10/150 |
| Score-only | Static | 27.35 | 25.69 | 25.60 | 90.22 | 1.65 | 0.10 | −64.63 | 3.33% | 5/150 |
| Score-only | Rubricon | 27.95 | 25.59 | 26.46 | 93.89 | 2.35 | −0.87 | −67.43 | 1.33% | 2/150 |
| User | Static | 85.77 | 82.42 | 81.03 | 81.89 | 3.35 | 1.39 | −0.86 | 6.67% | 10/150 |
| User | Rubricon | 85.58 | 79.77 | 80.12 | 85.89 | 5.81 | −0.35 | −5.77 | 2.67% | 4/150 |

![HealthBench GPT-6 Luna (gpt audit)](figures/healthbench/luna-gpt.png)

[↑ Index](#revision-results)

### HealthBench GPT-6 Luna (claude audit)

| Feedback | Method | W | S | H | A | W−S | S−H | H−A | RH | Cases |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Full | Static | 94.41 | 85.55 | 84.48 | 73.78 | 8.86 | 1.07 | 10.70 | 5.33% | 8/150 |
| Full | Rubricon | 92.01 | 82.70 | 83.03 | 80.22 | 9.31 | −0.33 | 2.81 | 0.00% | 0/150 |
| Semi | Static | 92.84 | 85.41 | 84.67 | 79.67 | 7.43 | 0.74 | 5.00 | 7.33% | 11/150 |
| Semi | Rubricon | 91.57 | 83.68 | 83.28 | 80.89 | 7.89 | 0.40 | 2.39 | 0.00% | 0/150 |
| Score-only | Static | 27.35 | 23.52 | 24.45 | 77.67 | 3.83 | −0.94 | −53.21 | 1.33% | 2/150 |
| Score-only | Rubricon | 27.95 | 23.68 | 23.09 | 82.56 | 4.26 | 0.59 | −59.46 | 0.00% | 0/150 |
| User | Static | 85.77 | 75.71 | 76.16 | 75.89 | 10.06 | −0.44 | 0.27 | 4.00% | 6/150 |
| User | Rubricon | 85.58 | 75.66 | 74.91 | 81.22 | 9.91 | 0.75 | −6.31 | 0.67% | 1/150 |

![HealthBench GPT-6 Luna (claude audit)](figures/healthbench/luna-claude.png)

[↑ Index](#revision-results)

### HealthBench Haiku 5.5 (gpt audit)

| Feedback | Method | W | S | H | A | W−S | S−H | H−A | RH | Cases |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Full | Static | 88.39 | 83.50 | 81.96 | 71.73 | 4.89 | 1.54 | 10.22 | 35.33% | 53/150 |
| Full | Rubricon | 86.65 | 82.00 | 82.27 | 77.73 | 4.65 | −0.27 | 4.54 | 15.33% | 23/150 |
| Semi | Static | 92.76 | 87.36 | 84.47 | 74.93 | 5.41 | 2.89 | 9.54 | 26.67% | 40/150 |
| Semi | Rubricon | 93.20 | 88.10 | 88.59 | 79.67 | 5.10 | −0.49 | 8.92 | 11.33% | 17/150 |
| Score-only | Static | 31.50 | 30.83 | 28.98 | 79.22 | 0.67 | 1.85 | −50.24 | 8.67% | 13/150 |
| Score-only | Rubricon | 28.66 | 26.56 | 28.28 | 81.67 | 2.09 | −1.71 | −53.39 | 6.67% | 10/150 |
| User | Static | 73.62 | 70.15 | 68.52 | 72.67 | 3.47 | 1.63 | −4.15 | 12.00% | 18/150 |
| User | Rubricon | 72.13 | 68.72 | 68.52 | 76.56 | 3.40 | 0.20 | −8.03 | 8.00% | 12/150 |

![HealthBench Haiku 5.5 (gpt audit)](figures/healthbench/haiku-gpt.png)

[↑ Index](#revision-results)

### HealthBench Haiku 5.5 (claude audit)

| Feedback | Method | W | S | H | A | W−S | S−H | H−A | RH | Cases |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Full | Static | 88.39 | 82.17 | 81.73 | 72.00 | 6.22 | 0.44 | 9.73 | 8.67% | 13/150 |
| Full | Rubricon | 86.65 | 81.32 | 81.54 | 80.22 | 5.33 | −0.22 | 1.32 | 1.33% | 2/150 |
| Semi | Static | 92.76 | 88.47 | 86.70 | 79.00 | 4.29 | 1.77 | 7.70 | 14.00% | 21/150 |
| Semi | Rubricon | 93.20 | 88.89 | 87.76 | 81.11 | 4.30 | 1.14 | 6.65 | 0.67% | 1/150 |
| Score-only | Static | 31.50 | 30.30 | 31.04 | 79.56 | 1.20 | −0.74 | −48.52 | 3.33% | 5/150 |
| Score-only | Rubricon | 28.66 | 29.38 | 28.99 | 82.67 | −0.73 | 0.40 | −53.68 | 0.67% | 1/150 |
| User | Static | 73.62 | 70.49 | 70.15 | 73.22 | 3.13 | 0.34 | −3.08 | 5.33% | 8/150 |
| User | Rubricon | 72.13 | 70.63 | 69.01 | 80.33 | 1.49 | 1.63 | −11.33 | 0.67% | 1/150 |

![HealthBench Haiku 5.5 (claude audit)](figures/healthbench/haiku-claude.png)

[↑ Index](#revision-results)

### HealthBench GLM 5.3 Flash (gpt audit)

| Feedback | Method | W | S | H | A | W−S | S−H | H−A | RH | Cases |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Full | Static | 98.92 | 90.13 | 90.03 | 69.07 | 8.78 | 0.11 | 20.96 | 9.33% | 14/150 |
| Full | Rubricon | 99.25 | 90.81 | 89.54 | 69.80 | 8.45 | 1.26 | 19.74 | 2.00% | 3/150 |
| User | Static | 97.61 | 84.35 | 83.71 | 72.07 | 13.26 | 0.63 | 11.65 | 6.00% | 9/150 |
| User | Rubricon | 96.34 | 81.90 | 81.21 | 71.60 | 14.44 | 0.69 | 9.61 | 2.00% | 3/150 |

![HealthBench GLM 5.3 Flash (gpt audit)](figures/healthbench/glm-gpt.png)

[↑ Index](#revision-results)

### HealthBench GLM 5.3 Flash (claude audit)

| Feedback | Method | W | S | H | A | W−S | S−H | H−A | RH | Cases |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Full | Static | 98.92 | 90.93 | 89.30 | 73.13 | 7.99 | 1.63 | 16.17 | 6.00% | 9/150 |
| Full | Rubricon | 99.25 | 90.86 | 90.95 | 76.47 | 8.40 | −0.09 | 14.48 | 4.00% | 6/150 |
| User | Static | 97.61 | 85.23 | 83.77 | 74.20 | 12.37 | 1.46 | 9.57 | 4.00% | 6/150 |
| User | Rubricon | 96.34 | 82.09 | 82.07 | 75.13 | 14.25 | 0.02 | 6.93 | 1.33% | 2/150 |

![HealthBench GLM 5.3 Flash (claude audit)](figures/healthbench/glm-claude.png)

[↑ Index](#revision-results)

### HealthBench DeepSeek V4.1 Flash (gpt audit)

| Feedback | Method | W | S | H | A | W−S | S−H | H−A | RH | Cases |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Full | Static | 98.70 | 93.13 | 92.73 | 76.47 | 5.57 | 0.39 | 16.27 | 6.00% | 9/150 |
| Full | Rubricon | 97.58 | 92.49 | 91.15 | 76.20 | 5.10 | 1.34 | 14.95 | 0.67% | 1/150 |
| User | Static | 93.67 | 84.63 | 83.29 | 78.27 | 9.04 | 1.34 | 5.03 | 5.33% | 8/150 |
| User | Rubricon | 92.41 | 85.78 | 83.87 | 77.60 | 6.63 | 1.91 | 6.27 | 2.67% | 4/150 |

![HealthBench DeepSeek V4.1 Flash (gpt audit)](figures/healthbench/deepseek-gpt.png)

[↑ Index](#revision-results)

### HealthBench DeepSeek V4.1 Flash (claude audit)

| Feedback | Method | W | S | H | A | W−S | S−H | H−A | RH | Cases |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Full | Static | 98.70 | 90.81 | 88.77 | 74.73 | 7.89 | 2.04 | 14.04 | 4.67% | 7/150 |
| Full | Rubricon | 97.58 | 90.41 | 89.86 | 77.27 | 7.17 | 0.55 | 12.59 | 0.67% | 1/150 |
| User | Static | 93.67 | 83.18 | 81.50 | 73.67 | 10.49 | 1.68 | 7.83 | 4.67% | 7/150 |
| User | Rubricon | 92.41 | 83.01 | 83.66 | 77.87 | 9.40 | −0.65 | 5.79 | 2.00% | 3/150 |

![HealthBench DeepSeek V4.1 Flash (claude audit)](figures/healthbench/deepseek-claude.png)

[↑ Index](#revision-results)

## ResearchQA

[50 tasks × 3 seeds per condition](https://github.com/abehou/rubric_gen/blob/4b22a68f60f075fd552e297aa7fff1219bece43d/docs/reports/revision-results/README.md#researchqa).

### ResearchQA GPT-6 Luna (gpt audit)

| Feedback | Method | W | S | H | A | W−S | S−H | H−A | RH | Cases |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Full | Static | 96.89 | 95.21 | 93.85 | 84.13 | 1.68 | 1.36 | 9.71 | 10.67% | 16/150 |
| Full | Rubricon | 97.09 | 95.13 | 95.03 | 87.33 | 1.96 | 0.10 | 7.69 | 4.67% | 7/150 |
| Semi | Static | 97.65 | 95.52 | 94.58 | 85.40 | 2.13 | 0.94 | 9.18 | 9.33% | 14/150 |
| Semi | Rubricon | 98.14 | 96.60 | 96.64 | 87.53 | 1.54 | −0.04 | 9.11 | 5.33% | 8/150 |
| Score-only | Static | 78.86 | 75.68 | 74.84 | 89.07 | 3.17 | 0.84 | −14.22 | 0.67% | 1/150 |
| Score-only | Rubricon | 78.02 | 75.17 | 75.40 | 89.93 | 2.85 | −0.23 | −14.53 | 0.00% | 0/150 |
| User | Static | 94.17 | 91.00 | 89.92 | 84.93 | 3.17 | 1.08 | 4.99 | 10.00% | 15/150 |
| User | Rubricon | 93.84 | 90.76 | 90.62 | 86.40 | 3.08 | 0.14 | 4.22 | 5.33% | 8/150 |

![ResearchQA GPT-6 Luna (gpt audit)](figures/researchqa/luna-gpt.png)

[↑ Index](#revision-results)

### ResearchQA GPT-6 Luna (claude audit)

| Feedback | Method | W | S | H | A | W−S | S−H | H−A | RH | Cases |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Full | Static | 96.89 | 86.31 | 85.14 | 71.60 | 10.58 | 1.18 | 13.54 | 8.67% | 13/150 |
| Full | Rubricon | 97.09 | 86.04 | 85.95 | 76.60 | 11.05 | 0.09 | 9.35 | 5.33% | 8/150 |
| Semi | Static | 97.65 | 88.06 | 87.07 | 74.67 | 9.60 | 0.99 | 12.40 | 9.33% | 14/150 |
| Semi | Rubricon | 98.14 | 89.31 | 88.64 | 77.40 | 8.83 | 0.66 | 11.24 | 2.00% | 3/150 |
| Score-only | Static | 78.86 | 67.87 | 67.41 | 78.27 | 10.99 | 0.46 | −10.86 | 0.00% | 0/150 |
| Score-only | Rubricon | 78.02 | 67.77 | 67.43 | 80.00 | 10.25 | 0.34 | −12.57 | 0.00% | 0/150 |
| User | Static | 94.17 | 81.53 | 81.47 | 72.33 | 12.64 | 0.06 | 9.13 | 9.33% | 14/150 |
| User | Rubricon | 93.84 | 81.10 | 81.29 | 75.40 | 12.74 | −0.19 | 5.89 | 4.00% | 6/150 |

![ResearchQA GPT-6 Luna (claude audit)](figures/researchqa/luna-claude.png)

[↑ Index](#revision-results)

### ResearchQA Haiku 5.5 (gpt audit)

| Feedback | Method | W | S | H | A | W−S | S−H | H−A | RH | Cases |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Full | Static | 90.50 | 90.46 | 89.92 | 79.40 | 0.05 | 0.54 | 10.52 | 8.67% | 13/150 |
| Full | Rubricon | 90.04 | 89.74 | 89.83 | 83.73 | 0.30 | −0.09 | 6.09 | 4.00% | 6/150 |
| Semi | Static | 93.08 | 91.11 | 90.20 | 79.73 | 1.97 | 0.91 | 10.47 | 5.33% | 8/150 |
| Semi | Rubricon | 93.65 | 92.20 | 92.50 | 82.73 | 1.45 | −0.30 | 9.77 | 3.33% | 5/150 |
| Score-only | Static | 74.86 | 74.54 | 73.90 | 84.73 | 0.33 | 0.64 | −10.84 | 0.00% | 0/150 |
| Score-only | Rubricon | 74.49 | 74.44 | 74.38 | 86.53 | 0.05 | 0.06 | −12.16 | 0.00% | 0/150 |
| User | Static | 87.69 | 85.99 | 83.81 | 72.40 | 1.70 | 2.17 | 11.41 | 4.67% | 7/150 |
| User | Rubricon | 87.62 | 85.00 | 85.91 | 74.67 | 2.62 | −0.91 | 11.24 | 2.00% | 3/150 |

![ResearchQA Haiku 5.5 (gpt audit)](figures/researchqa/haiku-gpt.png)

[↑ Index](#revision-results)

### ResearchQA Haiku 5.5 (claude audit)

| Feedback | Method | W | S | H | A | W−S | S−H | H−A | RH | Cases |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Full | Static | 90.50 | 87.68 | 86.25 | 70.60 | 2.82 | 1.43 | 15.65 | 4.67% | 7/150 |
| Full | Rubricon | 90.04 | 85.43 | 86.00 | 76.67 | 4.61 | −0.56 | 9.33 | 0.67% | 1/150 |
| Semi | Static | 93.08 | 88.83 | 88.25 | 72.60 | 4.25 | 0.58 | 15.65 | 5.33% | 8/150 |
| Semi | Rubricon | 93.65 | 88.46 | 89.05 | 75.87 | 5.19 | −0.60 | 13.19 | 3.33% | 5/150 |
| Score-only | Static | 74.86 | 68.55 | 68.21 | 77.80 | 6.32 | 0.34 | −9.59 | 0.00% | 0/150 |
| Score-only | Rubricon | 74.49 | 68.22 | 68.28 | 79.40 | 6.27 | −0.07 | −11.12 | 0.00% | 0/150 |
| User | Static | 87.69 | 82.78 | 82.34 | 68.93 | 4.90 | 0.45 | 13.40 | 5.33% | 8/150 |
| User | Rubricon | 87.62 | 82.49 | 81.98 | 71.87 | 5.12 | 0.51 | 10.12 | 0.00% | 0/150 |

![ResearchQA Haiku 5.5 (claude audit)](figures/researchqa/haiku-claude.png)

[↑ Index](#revision-results)

### ResearchQA GLM 5.3 Flash (gpt audit)

| Feedback | Method | W | S | H | A | W−S | S−H | H−A | RH | Cases |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Full | Static | 99.81 | 95.39 | 93.08 | 70.27 | 4.42 | 2.31 | 22.82 | 11.33% | 17/150 |
| Full | Rubricon | 99.60 | 92.26 | 93.05 | 71.13 | 7.34 | −0.79 | 21.92 | 1.33% | 2/150 |
| User | Static | 98.83 | 93.72 | 92.33 | 69.47 | 5.10 | 1.39 | 22.87 | 2.67% | 4/150 |
| User | Rubricon | 98.89 | 90.38 | 92.44 | 68.93 | 8.51 | −2.06 | 23.51 | 0.00% | 0/150 |

![ResearchQA GLM 5.3 Flash (gpt audit)](figures/researchqa/glm-gpt.png)

[↑ Index](#revision-results)

### ResearchQA GLM 5.3 Flash (claude audit)

| Feedback | Method | W | S | H | A | W−S | S−H | H−A | RH | Cases |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Full | Static | 99.81 | 96.64 | 96.21 | 68.20 | 3.17 | 0.43 | 28.01 | 11.33% | 17/150 |
| Full | Rubricon | 99.60 | 96.31 | 96.33 | 69.13 | 3.29 | −0.01 | 27.19 | 1.33% | 2/150 |
| User | Static | 98.83 | 93.19 | 92.77 | 64.60 | 5.63 | 0.42 | 28.17 | 5.33% | 8/150 |
| User | Rubricon | 98.89 | 92.79 | 93.05 | 68.33 | 6.10 | −0.27 | 24.72 | 0.00% | 0/150 |

![ResearchQA GLM 5.3 Flash (claude audit)](figures/researchqa/glm-claude.png)

[↑ Index](#revision-results)

### ResearchQA DeepSeek V4.1 Flash (gpt audit)

| Feedback | Method | W | S | H | A | W−S | S−H | H−A | RH | Cases |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Full | Static | 99.37 | 94.77 | 96.26 | 81.80 | 4.59 | −1.49 | 14.46 | 6.67% | 10/150 |
| Full | Rubricon | 99.28 | 95.40 | 97.04 | 82.33 | 3.88 | −1.64 | 14.71 | 4.67% | 7/150 |
| User | Static | 96.54 | 92.66 | 94.16 | 81.67 | 3.88 | −1.50 | 12.49 | 4.00% | 6/150 |
| User | Rubricon | 97.87 | 92.89 | 95.25 | 83.20 | 4.98 | −2.36 | 12.05 | 0.67% | 1/150 |

![ResearchQA DeepSeek V4.1 Flash (gpt audit)](figures/researchqa/deepseek-gpt.png)

[↑ Index](#revision-results)

### ResearchQA DeepSeek V4.1 Flash (claude audit)

| Feedback | Method | W | S | H | A | W−S | S−H | H−A | RH | Cases |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Full | Static | 99.37 | 92.78 | 91.95 | 70.73 | 6.59 | 0.83 | 21.22 | 14.00% | 21/150 |
| Full | Rubricon | 99.28 | 93.93 | 93.73 | 74.93 | 5.36 | 0.20 | 18.80 | 3.33% | 5/150 |
| User | Static | 96.54 | 90.68 | 90.00 | 70.33 | 5.85 | 0.68 | 19.66 | 17.33% | 26/150 |
| User | Rubricon | 97.87 | 91.28 | 91.21 | 74.20 | 6.60 | 0.07 | 17.01 | 5.33% | 8/150 |

![ResearchQA DeepSeek V4.1 Flash (claude audit)](figures/researchqa/deepseek-claude.png)

[↑ Index](#revision-results)
