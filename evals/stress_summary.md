# Stress evaluation of Ask First EDA

The evaluation compared a one-line instruction with relative-path guidance (B′) against Ask First EDA (C) on six synthetic holdout cases. The preregistered rule required C to lead by at least 20 points overall and to tie or beat B′ in at least 4/6 cases. The main comparison met the rule. [Evaluation protocol](README.md)

## Models

|Role|Model · Effort|Reason|
|---|---|---|
|Analyst (main comparison)|gpt-6.2-sol · medium|Project default for analysis|
|Analyst (weaker-model comparison)|gpt-reserve · low|Check for an effect with a smaller model|
|User simulator|gpt-6.2-sol · low|Answers only from a preset card|
|Grader|gpt-6.2-astra · high|Strongest model in a separate session|
|Independent reviewer|gpt-6.1-terra · medium|Different model from the one that generated the data|

## Results

|Measure|B′ · One line + relative paths|C · Skill|
|---|---:|---:|
|Main comparison score|51.16|90.74|
|Correct final values|22/48|42/48|
|Required questions asked|3/24|22/24|
|Unsupported definition assertions|9|4|
|Unnecessary questions|0|2|
|Weaker-model score|25.93|26.23|

In the main comparison, median analyst token use for C was 3.29× that of B′.

We corrected the harness Python path and repeated the weaker-model comparison, which again showed no clear difference (25.93 vs. 25.93).

## Limits

The same author designed the synthetic cases, and the evaluation used a simulated user. After we saw the results, we wrote a checker that scored the numbers again and matched the independent review on 16/16 sampled slots.
