# Evaluation against the expected rankings

Written by `talentmatch evaluate`. Do not edit by hand: the next run replaces it.

- Date: 2026-12-25
- `SCORING_VERSION`: 5
- `HEALTH_VERSION`: 1. Health reports never change a score
- Resumes: 18, parsed on 2026-12-24

## How the numbers are computed

- **overlap@3** counts how many of the answer key's top 3 are in the system's top 3. Their order
  does not matter.
- **hit@5** says whether the answer key's first pick is in the system's top 5. It looks at that one
  pick only.
- **NDCG@5** gives the key's picks a worth of 3, 2 and 1, divides each by log2(place + 1) of the
  place the system gave it, and adds up its top 5. The sum is divided by that of the ideal order,
  so 1.000 is a perfect ranking and 0.000 means that no pick is in the top 5.
- **Biggest loss** compares the points lost out of 100 to skills, experience, education and the
  penalty for must-haves that are missing or only similar. It names the largest of the four.

## Results

| Job | overlap@3 | hit@5 | NDCG@5 |
|---|---|---|---|
| data_scientist.txt | 3 of 3 | yes | 1.000 |
| sales_executive.txt | 3 of 3 | yes | 1.000 |
| staff_nurse.txt | 3 of 3 | yes | 1.000 |
| **Overall** | 9 of 9 | 3 of 3 | 1.000 (mean) |

**Ties:** 2 of these 9 picks share their score with a resume just outside the top 3: arjun_menon.pdf (data_scientist.txt), imran_shaikh.pdf (sales_executive.txt). Equal scores are listed by file name, so with other names the overall overlap@3 could be as low as 7.

Top 5 of the system, with the place in the answer key in brackets:

| Job | 1 | 2 | 3 | 4 | 5 |
|---|---|---|---|---|---|
| data_scientist.txt | meera_iyer.pdf 60.00 (#1) | rohan_das.docx 52.50 (#2) | arjun_menon.pdf 50.00 (#3) | farah_khan.docx 50.00 | vikram_singh.pdf 34.69 |
| sales_executive.txt | karan_mehta.docx 85.71 (#1) | sneha_patil.pdf 62.95 (#2) | imran_shaikh.pdf 27.87 (#3) | nikhil_joshi.pdf 27.87 | aditi_rao.docx 27.37 |
| staff_nurse.txt | priya_ghosh.pdf 85.94 (#1) | ritika_sen.pdf 84.38 (#2) | sunita_mondal.docx 34.80 (#3) | geeta_tudu.pdf 22.92 | abhishek_roy.pdf 18.67 |

Picks that the system ranked outside its top 3:

| Job | Pick | System rank | Score | Biggest loss | Missing must-haves |
|---|---|---|---|---|---|
| - | none | - | - | - | - |

## What this does and doesn't show

This is a small set of hand-made, fictional resumes. The answer key (`seed/expected.md`) was
prepared by the same assistant that wrote those resumes and was then reviewed by the project's
owner, so this is a sanity check, not independent proof. It can show that a change broke something
obvious. It cannot show that the scores are fair or accurate for real people, and with three jobs a
single candidate moves every number a lot.

A stronger evaluation would use real resumes, with their owners' consent, for real openings in
several fields. Several recruiters who did not build the system would rank them without seeing its
scores, and their agreement with each other would show how close to them any system can get.
