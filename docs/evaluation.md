# Evaluation against the expected rankings

Written by `talentmatch evaluate`. Do not edit by hand: the next run replaces it.

- Date: 2026-12-24
- `SCORING_VERSION`: 4
- `HEALTH_VERSION`: none, resume health checks are not part of this build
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
| data_scientist.txt | 3 of 3 | yes | 0.922 |
| sales_executive.txt | 2 of 3 | yes | 0.985 |
| staff_nurse.txt | 3 of 3 | yes | 1.000 |
| **Overall** | 8 of 9 | 3 of 3 | 0.969 (mean) |

Top 5 of the system, with the place in the answer key in brackets:

| Job | 1 | 2 | 3 | 4 | 5 |
|---|---|---|---|---|---|
| data_scientist.txt | rohan_das.docx 67.50 (#2) | meera_iyer.pdf 62.50 (#1) | arjun_menon.pdf 55.00 (#3) | farah_khan.docx 52.50 | vikram_singh.pdf 37.50 |
| sales_executive.txt | karan_mehta.docx 92.86 (#1) | sneha_patil.pdf 64.29 (#2) | nikhil_joshi.pdf 30.13 | imran_shaikh.pdf 28.63 (#3) | aditi_rao.docx 28.38 |
| staff_nurse.txt | priya_ghosh.pdf 93.75 (#1) | ritika_sen.pdf 90.62 (#2) | sunita_mondal.docx 38.32 (#3) | geeta_tudu.pdf 26.06 | abhishek_roy.pdf 19.18 |

Picks that the system ranked outside its top 3:

| Job | Pick | System rank | Score | Biggest loss | Missing must-haves |
|---|---|---|---|---|---|
| sales_executive.txt | imran_shaikh.pdf (#3) | 4 | 28.63 | must-have penalty (-39.2 points) | B2B sales experience, Cold calling, CRM use |

## What this does and doesn't show

This is a small set of hand-made, fictional resumes. The answer key (`seed/expected.md`) was
prepared by the same assistant that wrote those resumes and was then reviewed by the project's
owner, so this is a sanity check, not independent proof. It can show that a change broke something
obvious. It cannot show that the scores are fair or accurate for real people, and with three jobs a
single candidate moves every number a lot.

A stronger evaluation would use real resumes, with their owners' consent, for real openings in
several fields. Several recruiters who did not build the system would rank them without seeing its
scores, and their agreement with each other would show how close to them any system can get.
