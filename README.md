# TalentMatch

[![CI](https://github.com/Adityasengupta41/Talent-Match/actions/workflows/ci.yml/badge.svg)](https://github.com/Adityasengupta41/Talent-Match/actions/workflows/ci.yml)

Resume and job matching that shows its reasons, for recruiters and candidates in any field.

Recruiters post a job description and see the best candidates, each with a score, the evidence and
the gaps. Candidates upload a CV and see every open job ranked, with what is missing and a tip.

## Live demo

**<https://talentmatch-azvm.onrender.com>**

| Account | Email | Password |
|---|---|---|
| Recruiter | `demo-recruiter@talentmatch.dev` | `<demo password: ask Adi>` |
| Candidate | `demo-candidate@talentmatch.dev` | `<demo password: ask Adi>` |

The free server goes to sleep when nobody uses it, so the first load takes about a minute. All
people, companies and hospitals in the demo are fictional.

## Screenshots

| | |
|---|---|
| ![A job's ranked candidates with scores and evidence](docs/screenshots/recruiter-ranking.png) | ![The rubric editor for a job](docs/screenshots/recruiter-rubric.png) |
| ![A CV with hidden instructions, flagged](docs/screenshots/health-injection.png) | ![A blind job with hidden identities](docs/screenshots/blind-job.png) |
| ![A candidate's ranked jobs with tips](docs/screenshots/candidate-jobs.png) | ![A candidate's Resume Health card](docs/screenshots/candidate-health.png) |

## What makes it different

- **Every skill has proof.** A skill counts only if it comes with a quote, and code checks that the
  quote really is in the resume. A skill without a surviving quote is dropped.
- **Code makes every number.** A language model reads the documents and writes the short texts. The
  scores, labels and skill matches come from ordinary code, so the same input always gives the same
  score.
- **No loose guessing between skills.** A skill matches by name, by a known other name, or, for
  phrases of two words or more, by similar meaning. A similar phrase is shown as "similar to" and
  earns half the credit. Single words such as "Java" and "Python" never match by similarity.
- **Resume Health.** Text that a reader cannot see is removed before the resume is read. Instructions
  aimed at an AI and likely keyword stuffing are flagged to the recruiter. If a layout is hard to read, the recruiter is told
  to look at the CV in person instead of trusting a low score.
- **Blind screening.** A recruiter can hide names, contact details and colleges for a job. An identity
  can be revealed only after shortlisting, and each reveal is recorded and cannot be undone.
- **Users cannot edit scores.** The database itself refuses it, through row-level security: rules that
  decide, for each row, who may read or change it.

## How matching works

The short version; the full rules are in [docs/how-it-works.md](docs/how-it-works.md).

1. **Read the file.** Code takes the visible text out of the PDF or Word file and sets hidden text
   aside.
2. **Turn it into facts.** The language model lists skills with quotes, work dates and education. Code
   checks every quote. A file that was already read is not sent to the model again.
3. **Turn the job into a rubric.** The model drafts must-have and nice-to-have skills, other names for
   them, and the years and education asked for. The recruiter can edit the draft before saving it.
4. **Match the skills.** By name first, then by other names, then by the similarity of phrases, which a
   small model on the server measures.
5. **Score.** Code calculates the score below and stores it. Recruiters and candidates see the same
   number.
6. **Explain.** The model writes a verdict for a job's top 5 candidates and a tip for a candidate's top
   10 jobs, from numbers it is given. If it is not available, fixed template texts are used.

```
score = 100 × (0.5 × skills + 0.3 × experience + 0.2 × education) × must-have factor
```

- **Skills:** the share of the job's skills that the resume shows. A must-have counts double. A skill
  that is only listed, never shown in use, earns half. So does one that is only similar.
- **Experience:** years worked divided by years asked for, at most 1. Internships count half, unless the
  job counts them in full.
- **Education:** 1 at or above the level asked for, 0.5 one level below, otherwise 0.
- **Must-have factor:** multiplied by 0.75 for each missing must-have, and by 0.875 for each that is
  only similar.

The three weights are the defaults, and a recruiter can change them for each job.

| Score | Label |
|---|---|
| 75 or more | Apply |
| 50 to 74.99 | Stretch |
| below 50 | Skip |

## Architecture

```mermaid
flowchart LR
    U[Recruiter or candidate] --> P[Streamlit pages]
    P --> D[Data layer<br/>acts as the signed-in user]
    P --> L[Pipeline<br/>read, match, score]
    D --> S
    L --> A[Backend writer<br/>service-role key]
    A --> S
    L --> G[Groq<br/>language model]
    L --> F[fastembed<br/>phrase similarity, on the server]
    subgraph S[Supabase]
        AU[Auth]
        DB[(Postgres with<br/>row-level security)]
        ST[Private file storage]
    end
```

The service-role key bypasses the database's access rules, so only one module, `db/admin.py`, builds a
client with it, and that code runs on the server and never in the browser. Pages read and write through
`db/data.py` as the signed-in user, so the access rules apply there; only the pipeline, which stores
parsed resumes and scores, and the short-lived links to CV files use the key.

## Results

**Ranking quality**, against an answer key for three jobs and 18 sample resumes. Create the numbers with
`uv run talentmatch evaluate`, which needs saved parses of the sample files; the method is explained in [docs/evaluation.md](docs/evaluation.md).

| Job | overlap@3 | hit@5 | NDCG@5 |
|---|---|---|---|
| Data scientist | 3 of 3 | yes | 1.000 |
| Sales executive | 3 of 3 | yes | 1.000 |
| Staff nurse | 3 of 3 | yes | 1.000 |
| **Overall** | 9 of 9 | 3 of 3 | 1.000 |

*overlap@3*: how many of the key's top 3 are in the system's top 3. *hit@5*: whether the key's first pick
is in the top 5. *NDCG@5*: how close the order is to the ideal one, where 1 is perfect.

**These numbers flatter the system.** Two of the nine picks share their score with a resume just outside
the top 3, and only the alphabetical order of the file names puts them ahead. With other names it could
be 7 of 9.

This is a sanity check and not independent proof. The set is small and made by hand. The answer key was
prepared by the same AI assistant that wrote the sample resumes, and was then reviewed by me.

**Tests:** 959 passed with `uv run pytest -q` on 25 December 2026. Another 24 checks, of the saved sample
parses, are marked as expected failures until the samples are parsed again with the newest prompts; 16
of them already pass. Tests never call a real service.

**Memory:** 322 MB at its highest while processing one CV and scoring one job with 19 resumes, measured
on Windows without a browser session. The free server has 512 MB and runs Linux, so its number will differ.

## Run it locally

You need [uv](https://docs.astral.sh/uv/), a Groq API key and a Supabase project with the tables, access
rules and storage bucket described in [docs/schema.md](docs/schema.md). uv installs Python 3.13 by itself.

1. Install the packages: `uv sync`
2. Copy `.env.example` to `.env` and fill it in. Never commit `.env`.

   | Name | What it is |
   |---|---|
   | `SUPABASE_URL` | the address of your Supabase project |
   | `SUPABASE_ANON_KEY` | its public key |
   | `SUPABASE_SERVICE_ROLE_KEY` | its secret key |
   | `GROQ_API_KEY` | your Groq key |
   | `GROQ_MODEL` | the language model, such as `openai/gpt-oss-120b` |
   | `DEMO_RECRUITER_PASSWORD`, `DEMO_CANDIDATE_PASSWORD` | only for the demo accounts |

3. Check the keys, then the whole setup:

   ```
   uv run --with python-dotenv --with httpx scripts/check_env.py
   uv run talentmatch doctor
   ```

4. Start the app: `uv run streamlit run app/Home.py`, then open <http://localhost:8501>.
5. Run the tests: `uv run pytest`

To put it online, follow [docs/deploy.md](docs/deploy.md).

## Project structure

```
app/                  the Streamlit pages: login, recruiter, candidate
src/talentmatch/
  core/               reading files, Resume Health, parsing, matching, scoring, blind mode
  db/                 Supabase access: one module for users, one for the backend
  ui/                 cards, forms and views that the pages share
  cli.py              the talentmatch command: doctor, rank, evaluate, warmup, smoke
seed/                 sample jobs and resumes, the answer key and the demo loader
tests/                the test suite, with stand-ins for Supabase and Groq
docs/                 how it works, database, evaluation and deployment notes
.github/workflows/    lint and tests on every push
render.yaml           the Render service
```

## Limits and next steps

**Limits**

- The free Groq plan reads about one new resume a minute, so a large upload takes a while.
- The free server sleeps when it is idle, and it has 512 MB of memory.
- A scanned resume without a text layer is refused, because the app does not read text in pictures.
- The evaluation is small, and nobody outside the project has judged the rankings.
- Blind mode is a screening aid and not a security boundary. A determined recruiter could still read an
  applicant's profile through the database's own interface.
- Resume Health flags suspicious text, but it cannot catch every trick. A flag does not lower the score,
  so a CV that only lists the right skills can still rank high.
- Refreshing the page signs you out.

**Next steps**

- A quality check for job descriptions
- Tips for tailoring a resume to one job
- Support for Japanese job descriptions and the rirekisho, the standard Japanese resume form
