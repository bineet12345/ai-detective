# Results

| Measure                        | team v4, gpt-oss-120b | team v3, gpt-oss-120b | team v2, gpt-oss-120b | team v1, gpt-oss-120b |
|--------------------------------|-----------------------|-----------------------|-----------------------|-----------------------|
| Cases run                      | 1/16                  | 2/16                  | 2/16                  | 4/16                  |
| Exact cause                    | 0/1                   | 1/2                   | 0/2                   | 1/4                   |
| Exact or partial               | 0/1                   | 1/2                   | 0/2                   | 3/4                   |
| Exact on fresh cases           | -                     | -                     | -                     | -                     |
| False alarms                   | -                     | -                     | -                     | -                     |
| Guessed an event               | 0/1                   | 0/2                   | 0/2                   | 1/4                   |
| Claims with unverified numbers | 1/5                   | 0/12                  | 0/13                  | 0/22                  |
| Queries that failed            | 2/11                  | 0/20                  | 2/20                  | 0/34                  |
| Average model calls            | 14.0                  | 10.5                  | 11.5                  | 9.8                   |
| Average tokens                 | 53,070                | 32,282                | 32,490                | 25,979                |

## Each case

| Case                   | team v4, gpt-oss-120b | team v3, gpt-oss-120b | team v2, gpt-oss-120b | team v1, gpt-oss-120b |
|------------------------|-----------------------|-----------------------|-----------------------|-----------------------|
| case_01                | -                     | exact                 | wrong                 | partial               |
| case_02                | wrong                 | wrong                 | wrong                 | wrong                 |
| case_03                | -                     | -                     | -                     | exact                 |
| case_04                | -                     | -                     | -                     | partial               |
| case_05                | -                     | -                     | -                     | -                     |
| case_06                | -                     | -                     | -                     | -                     |
| case_07                | -                     | -                     | -                     | -                     |
| case_08                | -                     | -                     | -                     | -                     |
| case_09                | -                     | -                     | -                     | -                     |
| case_10                | -                     | -                     | -                     | -                     |
| case_11 (no real drop) | -                     | -                     | -                     | -                     |
| case_12 (no real drop) | -                     | -                     | -                     | -                     |
| case_13                | -                     | -                     | -                     | -                     |
| case_14                | -                     | -                     | -                     | -                     |
| case_15                | -                     | -                     | -                     | -                     |
| case_16                | -                     | -                     | -                     | -                     |

Exact = the right event with every detail. Partial = the right event with some details. Cases 11-16 were added after the agents were built. Only compare runs that cover the same cases.
