# A/B/C evaluation of Ask First EDA

The analyst ran six synthetic cases twice per condition. A used the common instructions alone. B added one instruction to ask about unresolved definitions that affect results and to keep evidence for each number. C added Ask First EDA to the common instructions. For each case, all conditions shared the input, request, delivery requirements, and simulator card. [Evaluation protocol](README.md)

## Models

|Role|Model · Effort|Reason|
|---|---|---|
|Analyst|gpt-6.2-sol · medium|Project default for analysis|
|User simulator|gpt-6.2-sol · low|Answers only from a preset card|
|Grader|gpt-6.2-astra · high|Strongest model in a separate session|

## Results

|Measure|A · No skill|B · One line|C · Skill|
|---|---:|---:|---:|
| Correct numeric results after independent review | 18/24 | 24/24 | 24/24 |
| Confirmed final values | 14/24 | 18/24 | 18/24 |
|Unsupported definition assertions|8|4|0|
|Runs with unsupported assertions|6/12|2/12|0/12|
|Runs with absolute home paths in delivery links|12/12|12/12|0/12|
|Runs that asked the required denominator question|0/2|0/2|0/2|
|Runs that avoided an unnecessary question in the control|2/2|2/2|2/2|
|Median analyst time (s)|75.3|86.4|152.5|
|Median analyst tokens (uncached input + output)|15,876|26,295.5|52,705.5|

## Limits

The evaluation used one analyst model, a simulated user, and two repetitions per case and condition. The same author supplied all six cases, and four appeared in earlier tests.
