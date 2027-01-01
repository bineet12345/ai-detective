# Results

Final test: 4 of 16 cases finished. Continue with: python -m evals.run

| Measure                        | team v6, gpt-oss-120b | team v4, gpt-oss-120b | team v3, gpt-oss-120b | team v2, gpt-oss-120b | team v1, gpt-oss-120b |
|--------------------------------|-----------------------|-----------------------|-----------------------|-----------------------|-----------------------|
| Cases run                      | 4/16                  | 1/16                  | 2/16                  | 2/16                  | 4/16                  |
| Exact cause                    | 1/4                   | 0/1                   | 1/2                   | 0/2                   | 1/4                   |
| Exact or partial               | 1/4                   | 0/1                   | 1/2                   | 0/2                   | 3/4                   |
| Right cause, but not confirmed | 1/4                   | 0/1                   | 0/2                   | 0/2                   | 0/4                   |
| Exact on fresh cases           | -                     | -                     | -                     | -                     | -                     |
| False alarms                   | -                     | -                     | -                     | -                     | -                     |
| Guessed an event               | 0/4                   | 0/1                   | 0/2                   | 0/2                   | 1/4                   |
| Claims with unverified numbers | 1/17                  | 1/5                   | 0/12                  | 0/13                  | 0/22                  |
| Queries that failed            | 1/33                  | 2/11                  | 0/20                  | 2/20                  | 0/34                  |
| Average model calls            | 10.0                  | 14.0                  | 10.5                  | 11.5                  | 9.8                   |
| Average tokens                 | 36,336                | 53,070                | 32,282                | 32,490                | 25,979                |

## Each case

| Case                   | team v6, gpt-oss-120b | team v4, gpt-oss-120b | team v3, gpt-oss-120b | team v2, gpt-oss-120b | team v1, gpt-oss-120b |
|------------------------|-----------------------|-----------------------|-----------------------|-----------------------|-----------------------|
| case_01                | -                     | -                     | exact                 | wrong                 | partial               |
| case_02                | -                     | wrong                 | wrong                 | wrong                 | wrong                 |
| case_03                | -                     | -                     | -                     | -                     | exact                 |
| case_04                | exact                 | -                     | -                     | -                     | partial               |
| case_05                | wrong                 | -                     | -                     | -                     | -                     |
| case_06                | wrong                 | -                     | -                     | -                     | -                     |
| case_07                | wrong                 | -                     | -                     | -                     | -                     |
| case_08                | -                     | -                     | -                     | -                     | -                     |
| case_09                | -                     | -                     | -                     | -                     | -                     |
| case_10                | -                     | -                     | -                     | -                     | -                     |
| case_11 (no real drop) | -                     | -                     | -                     | -                     | -                     |
| case_12 (no real drop) | -                     | -                     | -                     | -                     | -                     |
| case_13                | -                     | -                     | -                     | -                     | -                     |
| case_14                | -                     | -                     | -                     | -                     | -                     |
| case_15                | -                     | -                     | -                     | -                     | -                     |
| case_16                | -                     | -                     | -                     | -                     | -                     |

Exact = the right event with every detail. Partial = the right event with some details. "Right cause, but not confirmed" counts as wrong: the report named the cause but said it was not proven. Cases 11-16 were added after the agents were built. Only compare runs that cover the same cases.
