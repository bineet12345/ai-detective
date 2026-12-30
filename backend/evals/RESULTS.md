# Results

| Measure                        | team, gpt-oss-120b |
|--------------------------------|--------------------|
| Cases run                      | 4/16               |
| Exact cause                    | 2/4                |
| Exact or partial               | 3/4                |
| Exact on fresh cases           | -                  |
| False alarms                   | -                  |
| Claims with unverified numbers | 0/22               |
| Queries that failed            | 0/34               |
| Average model calls            | 9.8                |
| Average tokens                 | 25,979             |

## Each case

| Case                   | team, gpt-oss-120b |
|------------------------|--------------------|
| case_01                | partial            |
| case_02                | wrong              |
| case_03                | exact              |
| case_04                | exact              |
| case_05                | -                  |
| case_06                | -                  |
| case_07                | -                  |
| case_08                | -                  |
| case_09                | -                  |
| case_10                | -                  |
| case_11 (no real drop) | -                  |
| case_12 (no real drop) | -                  |
| case_13                | -                  |
| case_14                | -                  |
| case_15                | -                  |
| case_16                | -                  |

Exact = the right event with every detail. Partial = the right event with some details. Cases 11-16 were added after the agents were built. Only compare runs that cover the same cases.
