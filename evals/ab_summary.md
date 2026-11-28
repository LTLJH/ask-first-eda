# Earlier A/B evaluation of Ask First EDA

The exploratory evaluation compared runs with and without the skill in four case and flow pairs. The analyst used gpt-6.2-sol at medium effort. The user simulator used gpt-6.2-sol at low effort. [Evaluation protocol](README.md)

| Measure | No skill | Skill |
|---|---:|---:|
| Runs that passed the overall and numeric checks | 3/4 | 8/10 |
| Runs that delivered a report | 0/4 | 10/10 |

## Lightweight revision

A separate comparison ran each case and flow twice before and twice after the revision. All 12 runs passed the overall and numeric checks.

| Measure | Before | After |
|---|---:|---:|
| Average quality score (out of 12) | 11.17 | 11.67 |
| Commands | 58 | 58 |
| Uncached input + output tokens | 1,248,141 | 885,009 |
| Total input tokens | 10,846,682 | 9,372,736 |
| Analyst time (s) | 1,521 | 1,464 |
