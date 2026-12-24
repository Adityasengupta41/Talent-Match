# How TalentMatch works

TalentMatch compares resumes with jobs and shows its reasons. This page describes the rules as the
code applies them. The database itself is described in [schema.md](schema.md).

The measurements on this page were made on 2026-12-25 with scoring version 5, without calling the
language model. [Where the numbers come from](#where-the-numbers-come-from) says how.

## From upload to score

1. **Read the file.** `core/health.py` splits a PDF or Word file into text a person can see and text
   that is hidden. Only the visible text goes on.
2. **Parse it.** A language model (a program that reads and writes text, here run by Groq) copies
   facts out of the resume into a fixed form: skills with quotes, dates of work, education.
3. **Check it.** `core/parsing.py` looks up every quote in the resume text and drops those that are
   not there.
4. **Score it.** `core/scoring.py` compares the profile with the job. This is plain arithmetic.
5. **Explain it.** The model writes a short verdict for the recruiter and a tip for the candidate,
   from the finished result.

A job description takes the same path into a **rubric**: must-have skills, nice-to-have skills,
minimum years, education level and deal-breakers. The recruiter can edit all of it. Deal-breakers are
shown but never scored.

Each resume and job pair gets one row in the table `matches`. The recruiter and the candidate see the
same score, sorted differently.

## The score

```
score = 100 × (0.5 × skills + 0.3 × experience + 0.2 × education) × must-have multiplier
```

The recruiter can change the three weights. Each part is between 0 and 1.

| Part | Rule |
|---|---|
| Skills | The credit earned, divided by the credit possible. A must-have counts twice as much as a nice-to-have. |
| Experience | Years shown divided by years asked for, at most 1. |
| Education | 1 at or above the level asked for, 0.5 one level below, otherwise 0. |
| Must-have multiplier | × 0.75 for each missing must-have, × 0.875 for each one matched only by a similar skill. |

| Label | Score |
|---|---|
| Apply | 75 or more |
| Stretch | 50 up to 75 |
| Skip | below 50 |

Take a job with four must-haves and no nice-to-haves, and a candidate who meets the experience and
education asked for and shows each skill they have in use:

| Missing must-haves | Score | Label |
|---|---|---|
| 0 | 100.00 | Apply |
| 1 | 65.62 | Stretch |
| 2 | 42.19 | Skip |

**Years** are added up by code from the dates of work (`years_of_experience`). Overlapping months count
once. An internship month counts half, unless the job says that internships count in full. Work that
still goes on counts up to the day the resume was read, so a score does not drift from day to day. A
resume without any dates falls back on the years it claims in words.

**A degree still being studied** counts in full, and the verdict is told that it is not finished.

## Matching skills

Each job skill is tried in three ways, in this order. The first hit wins.

1. **Exact name**, after both names are normalised.
2. **Alias**: another name for the job skill, also compared as a name.
3. **Similar phrase**, compared by meaning.

**Normalising** (`normalise_name`) ignores case, spacing, dashes and slashes. It drops generic words at
the end, such as "development" or "certification", and a vendor at the start, such as "Adobe". So
"Adobe Photoshop" equals "photoshop", while C, C++ and C# stay apart. A short form in brackets counts
on its own: "Retrieval-Augmented Generation (RAG)" is also found as "RAG".

**Aliases** come from the model when a job description is drafted, at most six for each skill, and the
recruiter can edit them. The rule for an alias is that whoever has it must have the skill: QuickBooks
proves accounting software. The **tool guard** (`_may_be_broader`) enforces this for tools with a
one-word name. It drops an alias of several words, such as "data visualization" for Tableau, unless
the alias contains the tool's name or the tool's name is its abbreviation.

**Similar phrases** use an embedding model (`BAAI/bge-small-en-v1.5`), which turns a text into 384
numbers so that texts with a similar meaning get similar numbers. The closeness of two texts is their
**cosine similarity**, where 1 means the same direction. Several limits apply:

- The similarity must be at least 0.75.
- Both names need at least two core words. One-word names never match this way.
- Aliases are not compared by meaning, only by name.
- The closest pair goes first, and each candidate skill is used once.
- A skill that already matched another job skill by name is not used again.

A similar skill earns half the credit and is always shown as "similar to …".

### Why similarity is not enough

The model rates these pairs, and only the last one is the same skill:

| Pair | Similarity |
|---|---|
| Java and JavaScript | 0.827 |
| Java and Python | 0.797 |
| deep learning frameworks and PyTorch | 0.585 |

No threshold separates them. The table below uses 15 pairs that should match, 15 that should not, and
one resume with 11 skills against 33 job skills it does not have.

| Rule | Right pairs found | Wrong pairs matched | Absent skills "found" on the resume |
|---|---|---|---|
| Similarity ≥ 0.65 | 13 of 15 | 3 of 15 | 15 of 33 |
| Similarity ≥ 0.75 | 8 of 15 | 1 of 15 | 3 of 33 |
| Similarity ≥ 0.80 | 4 of 15 | 1 of 15 | 0 of 33 |
| Current rules | 13 of 15 | 0 of 15 | 0 of 33 |

The resume column matters most, because each job skill is compared with every skill of a candidate. The
rules were designed with these pairs in view, so they are a regression test, not independent proof. The
two misses are "bookkeeping" for "accounts management" and "customer service" for "client support".

### Listed, learning and shown

- **Shown in use:** the quote comes from a job, a project or another sentence. Full credit.
- **Only listed:** every quote comes from a skills list, a course or a certificate. Half credit. Code
  also recognises a list by its shape, whatever section the model names (`is_list_quote`).
- **Still learning:** never counts as a match. It is reported separately.

A skill that is only listed is not treated as missing, so it brings no must-have penalty. This has a
known side effect: a resume that lists every skill of a job without showing any, and meets the
experience and education asked for, scores exactly 75.00, which is an Apply. The recruiter sees "listed
only" on each of those skills.

## The evidence check

The model must copy a quote from the resume for every skill. `_find_quote` then searches the resume
text for it, ignoring case and line breaks and matching whole words only, so "JavaScript" is no proof
of Java. If the model shortened a quote with dots, the pieces must appear in order and close together,
and the full passage is stored instead. A quote that is not found is dropped. A skill without a quote is
dropped too (`_proven_skills`).

The 18 sample resumes gave 189 skills with 279 quotes. All 279 are in the resume texts, as they must be
after this check. It proves that the words are in the resume. It cannot prove that they are true.

## Resume Health

Every file gets a report. **Its flags never change a score.** They are shown to people instead.

**Attempts to trick the screening:**

| Check | What it looks for |
|---|---|
| Hidden text | PDF: invisible, white on a light background, under 2 points, or outside the page. Word: formatted as hidden, white, tiny, or in a header that Word never shows. |
| Text aimed at AI screeners | Phrases such as "ignore previous instructions", in hidden and visible text. |
| Repeated words | One word more than 8 times and at least 6% of all words. |
| Listed skills | 20 or more skills only listed and fewer than 3 shown in use. |

Hidden text is removed before the model sees the resume. White text on a dark background is visible, so
the page is drawn to see what lies behind it. The text layer of a scanned page is kept as well.

**Problems that make a file hard to read:**

| Check | File | Result |
|---|---|---|
| Two PDF readers (PyMuPDF and pypdf) get different text | PDF | warning or fail |
| Two columns | PDF | warning |
| Text that may be inside images | PDF | warning |
| Most text in tables | Word | warning |
| Contact details only in the header or footer | both | warning |
| No usual section headings | both | warning |
| No dates | both | warning |
| Garbled characters | both | fail |

**Parse confidence** sums up the second table (`parse_confidence`):

- **Low:** any fail, or a warning that the two readers disagree.
- **Medium:** two or more other warnings.
- **High:** everything else.

A low-confidence resume says "Review manually" and is listed under "Needs a human look", whatever its
score. Attempts at tricking do not lower the confidence, because they say nothing about how well the
file was read.

## Protection against instructions in a resume

A **prompt injection** is text that tries to give orders to a language model. There are several layers:

1. Hidden text never reaches the model.
2. Resume and job text always stands between `<resume>` or `<job>` tags, with the rule that nothing
   inside is an instruction. The text cannot close the tags itself (`wrap_untrusted`).
3. The form the model fills in has no field for a score, label or weight.
4. Every quote is checked against the resume.
5. A verdict that states a different score than the code worked out is replaced by a fixed text
   (`_checked`).

Visible text is not removed, only flagged. It could still influence which facts the model picks out. It
cannot set a score.

## Blind screening

A recruiter can switch blind screening on for a job. It is off by default. While it is on:

- Names, emails, phone numbers, links and colleges are hidden in quotes, verdicts, health samples and
  the CSV file. Gendered pronouns become neutral.
- Each candidate gets a pseudonym made from the id of the match, such as "Candidate 7F3A-91C2".
- The model writes the verdicts from the redacted result (`redact_matched`).
- The CV link is refused.

**Reveal rules.** Only a shortlisted candidate can be revealed. The time is stored in
`matches.revealed_at`, and a database trigger refuses to change it afterwards. Removing someone from the
shortlist does not hide them again. Switching blind screening off shows every candidate and asks for a
second click first.

**It changes no score.** Scoring never reads personal details. Scoring all 18 sample resumes for all 3
sample jobs with and without identity gave the same score, label and parts in 54 of 54 pairs.

**It is a screening aid, not a security boundary.** It covers what the app shows. A recruiter with
technical skill could still read an applicant's stored profile through the database's interface, because
they may see that applicant.

## Staying within the free limits

Groq's free plan allows 10 requests and 8,000 tokens a minute, and 100 requests and 200,000 tokens a
day. A token is a piece of a word. The budget is planned with about 3,900 tokens for one resume, so the
token limit is reached first, at roughly 50 new resumes a day. That is a planning figure from the build,
not a new measurement.

| Work | Model calls |
|---|---|
| Read a new resume | 1 |
| Read a job description | 1 |
| Verdicts for a job's top 5 | 1 for all five |
| Tips for a candidate's top 10 jobs | 1 for all ten |
| Compute scores | 0 |

- **Same file, one parse.** The profile is found again by the file's SHA-256 hash, a fingerprint of its
  bytes. The server computes it from the stored file, because a user could send a false one.
- **Same inputs, no work.** `inputs_hash` covers the scoring version, the profile, the rubric, the
  weights and blind mode. If it is unchanged, the stored row is kept.
- **Pacing.** A bulk upload waits so that it stays under 10 requests and 7,000 tokens in any 60 seconds
  (`Pacer` in `ui/bulk.py`).
- **Failures.** A busy or failing service is tried at most 3 times with growing waits. After that a
  fixed text built from the same numbers is used, and it is replaced on a later visit, 15 minutes later
  at the earliest. A new resume cannot be read during an outage, and the app says so.

## Security

**Roles.** An account is a recruiter or a candidate. The role is set at sign-up and cannot change.

**Row-level security** means that the database itself decides, for every row, who may read or write it.
Pages use the signed-in user's own connection, so these rules hold even if a page has a mistake:

- A candidate sees their own resume, applications and matches, and the open jobs.
- A recruiter sees their own jobs, their own uploads, and people who applied to their jobs.
- A candidate who was scored for a job but did not apply stays invisible to the recruiter.
- Files are private. Users reach only their own folder. A recruiter opens a CV through a link that works
  for 5 minutes, made after their own connection has found the match.

**Only the backend writes results.** Scores, parsed profiles and health reports are written with a
secret key that no page uses. In the app that key is used only in `db/admin.py`, and in the scripts in
`seed/`. In `matches`, a recruiter may change the status and the reveal time, nothing else. Nobody can
edit a score through the app's own access.

**The pages check too.** `Data.require_role` in `db/data.py` checks role and login on each call.

**Logs** mask emails, phone numbers, keys and quoted database rows (`logs.py`).

**How this was tested.** The project's build plan records 13 + 10 + 5 checks of these rules, run directly
in the database while it was built and undone afterwards. [schema.md](schema.md) lists what they covered.
They are not part of the automated tests, which use an in-memory stand-in for the database, so running
`pytest` does not test the real rules again.

## Where the numbers come from

- **Tests:** `uv run pytest -q` on commit `3a4c93a` gave 955 passed, 8 expected failures and 16
  unexpected passes. Those 24 check saved sample parses that are older than the current prompts.
- **Ranking:** `talentmatch evaluate` compares the sample rankings with an answer key. It needs saved
  parses, which are not in the repository. See [evaluation.md](evaluation.md) for the method and its
  limits, and check there which scoring version the saved report used.
- **Similarity table:** the pairs are in `tests/skill_pairs.py`, and `tests/test_calibration.py` checks
  the current rules with the real embedding model. The rows for similarity alone, the 54 blind pairs and
  the quote count come from a one-off script on the same code and sample files.

## Known limits

- The sample set is small: 18 fictional resumes and 3 jobs.
- Scanned resumes without a text layer are refused, because there is no text recognition.
- Only the first 9,000 characters of a resume are read by the model, about three full pages.
- The matching and the injection phrases are made for English.
