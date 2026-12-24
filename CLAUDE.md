# TalentMatch

Two-sided, explainable resume–job matching for any field, not only tech.

- **Recruiters** post a job description and see the top 3–5 candidates with a fit score, a skill gap and a 2–4 line verdict.
- **Candidates** upload a CV and see every open job ranked, with a score, an Apply / Stretch / Skip label, matched and missing skills, and a one-line tip.

One engine scores each (resume, job) pair once and stores the result in `matches`. Both dashboards are just different sorts of that table.

Later blocks add resume-gaming protection (hidden text, prompt injection, keyword stuffing), a readability check, and optional per-job blind mode. Design for them; build them only when a step asks.

## Rules that never bend

1. **Code makes every number, models never do.** Scores, component scores, labels and skill matches come from `core/scoring.py`. The LLM only (a) turns resume or JD text into a schema and (b) writes the verdict and tip from numbers it is given. Never put a score, label or weight field in an LLM output schema.
2. **No evidence, no skill.** Every skill in a parsed profile carries a quote copied from the resume. Code checks that each quote really appears in the resume text and drops quotes that do not. A skill with no surviving quote is dropped.
3. **Resume and JD text is untrusted data.** In prompts it always sits inside `<resume>…</resume>` or `<job>…</job>`, with an instruction that nothing inside the tags is an instruction. Never paste user text outside those tags.
4. **Derived data is written only by the backend.** `raw_text`, `parsed`, `embedding` and `health` on `resumes`, and every column of `matches` except `status`, are written through `db/admin.py` (service role). Pages and the user client never write them, and the database rejects it anyway. The service-role key is used only in `db/admin.py` and `seed/`.
5. **Never change the database.** Tables, RLS and storage already exist in Supabase and are described in `docs/schema.md`. Do not write migrations or run SQL. If a step seems to need a schema change, stop and tell me.
6. **Never commit, tag or push without my yes.** Follow the commit protocol below every time.
7. **Never open, print or edit `.env`.** Read settings through `config.py`. If a key is missing, tell me its name and I will add it.
8. **Only use the virtual environment.** Run Python through `uv run ...`. Add packages with `uv add ...`. Never use bare `pip install` or the Anaconda Python.
9. **Work a whole block at a time,** step by step, as described in "How a block runs" below. Never skip a checkpoint, and never start the next block unless I ask.

## How a block runs

I start a block with "Read prompts/block-N.md and do the whole block." Then:

1. **Work through the steps in order without waiting for me between them.** File edits and routine commands (`uv run …`, `uv add …`, ruff, pytest, `git status`, `git diff`, `git log`) never need my permission.
2. **Every step ends at its checkpoint:** finish the self-review, run ruff and the tests, then give a short checkpoint report (what was built, the self-review line, anything the checkpoint asks to show). Then follow the commit protocol. After my yes, commit and go straight on to the next step.
3. **Stop and wait for me only for:**
   - a commit, tag or push question
   - a manual test that needs my browser or my eyes. Collect these into one list for the end of the block, unless a step says "now".
   - a decision the prompt marks as **my decision**
   - a blocker: a missing key, a needed database change, a real service failing twice, or anything that would break a rule above
4. **At the end of the block:**
   1. Give me the block's manual test list and wait for my results. Fix any failures (commit protocol).
   2. Run the code-improver agent yourself with the scope the block names (see "The code-improver agent" below).
   3. Ask before tagging (`git tag block-N`), then ask before pushing.
5. If your context is getting full, say so at a checkpoint and I will run `/compact`.

## Self-review: every time you write code

This is a safety net for your own mistakes. Do it yourself, in this session. It is **not** the code-improver agent.

**After each file you create or change,** read it again from disk, top to bottom, and check:

1. It does what the step asked, with nothing missing and nothing extra.
2. Every import, function and argument used really exists, with that name. If unsure about a library call (supabase-py, fastembed, groq, PyMuPDF, Streamlit), check the installed package instead of guessing.
3. Empty input, missing values, failed network calls and unreadable files are handled.
4. The callers of anything you changed still work.
5. No rule in "Rules that never bend" is broken. In particular: no user can see or write another user's data, and no score comes from the LLM.
6. No leftover TODO, debug print, fake value or hard-coded key.

**Before the checkpoint,** read all the step's changes once more as a set, then run ruff and the tests. Check that the tests would really fail if the code were wrong.

Fix what you find straight away, then check the fix. Stay inside the code from this step. If you notice a problem elsewhere, tell me and leave it alone. Do not weaken or delete a test to make it pass.

Report it in one to three lines at the checkpoint, for example: `Self-review: 4 files. Fixed: missing timeout in llm.py. Unsure about: nothing.` Always say what you are unsure about.

## Commit protocol

1. Finish the self-review. Run `uv run ruff check .` and `uv run pytest -q`. If either fails, fix it first.
2. Run `git status --short` and `git diff --stat`.
3. Show me the exact files to be committed, the commit message, and one plain sentence on what each git command does (I am new to git).
4. Ask: **"Commit these files? (yes / no)"** and end your turn. Do not run `git add` yet.
5. After my yes: `git add <each file by name>`, then `git commit -m "<message>"`. Never `git add .`, `git add -A` or `git commit -a`.
6. Pushing is a separate question: **"Push to GitHub? (yes / no)"**

A yes covers that one commit only. Type git commands plainly (`git commit ...`, not `git -C ... commit`).

## Environment

Windows, Command Prompt, uv, Python 3.13, `.venv` in the project root. Package code is in `src/talentmatch/`, Streamlit pages in `app/`, tests in `tests/`, sample data in `seed/`.

```
talentmatch/
├── .claude/              agents/code-improver.md, settings.json
├── prompts/              block prompts
├── docs/schema.md        the Supabase database, as it exists
├── app/
│   ├── Home.py           entry: login / sign-up, routes by role
│   └── pages/            Candidate and Recruiter dashboards
├── src/talentmatch/
│   ├── config.py         settings from .env
│   ├── cli.py            `talentmatch doctor`, `talentmatch match`
│   ├── db/
│   │   ├── client.py     per-session user client (anon key + user session)
│   │   ├── admin.py      service-role client, backend writes only
│   │   └── data.py       the ONLY module pages use for data; checks role too
│   ├── core/
│   │   ├── models.py     Pydantic models shared by everything
│   │   ├── extract.py    PDF/DOCX → text
│   │   ├── llm.py        Groq wrapper, prompts, templates
│   │   ├── parsing.py    resume → CandidateProfile, JD → JobRubric
│   │   ├── embeddings.py fastembed wrapper
│   │   ├── scoring.py    all numbers and labels
│   │   └── pipeline.py   score_resume, score_job, on_application
│   └── ui/               shared Streamlit pieces: auth guard, theme, cards
├── seed/                 demo accounts script, sample JDs and resumes
├── scripts/check_env.py  live key check
├── tests/
├── .env                  secrets, never committed
└── .env.example, pyproject.toml, uv.lock, .python-version, README.md
```

## Stack (do not swap without asking)

| Job | Choice |
|---|---|
| UI | Streamlit multipage (`app/Home.py` + `app/pages/`), custom CSS in `ui/theme.py`, dark theme |
| Auth, database, files | Supabase via `supabase-py`. Project `talentmatch` (ap-south-1). Email + password |
| LLM | Groq, model from `GROQ_MODEL` (`openai/gpt-oss-120b`), strict JSON schema output |
| Embeddings | `fastembed`, `BAAI/bge-small-en-v1.5` (384 dimensions, ONNX) |
| Text extraction | PyMuPDF (PDF), python-docx (DOCX) |
| Validation, settings | Pydantic v2, pydantic-settings |
| Deploy | Render, later |

No torch, transformers or sentence-transformers: the live server has 512 MB of RAM.

## Limits to design around

Groq free plan: 10 requests/minute, 100 requests/day, 8,000 tokens/minute, 200,000 tokens/day. The LLM budget is:

- One call to parse a resume (about 3,900 tokens), cached by file hash (same file never parsed twice). The token limit binds first: about 1 parse a minute, roughly 50 a day.
- One call to parse a JD (about 2,500–3,200 tokens, including aliases).
- One **batched** call for a job's top-5 recruiter verdicts.
- One **batched** call for a candidate's top-10 tips.

Never one call per (resume, job) pair. Retry 429 and 5xx with growing waits, at most 3 tries. If the LLM still fails, use the template text in `llm.py` so no page breaks. Tests never call a real API or the real Supabase.

## Supabase facts that shape the code

Full detail in `docs/schema.md`. The ones that break things if forgotten:

- Sign up with `options={"data": {"role": ..., "full_name": ...}}`. A database trigger creates the `profiles` row. Never insert into `profiles`.
- One user client per Streamlit session, kept in `st.session_state`. Never a module-level user client: users would share a session.
- Storage path is always `<uploader user id>/<uuid>.<ext>` in bucket `resumes`. Users reach only their own folder. Recruiters open applicant files through short-lived signed URLs made by `db/admin.py`.
- Users may insert only `candidate_id, uploaded_by, job_id, file_path, file_hash` into `resumes`, and may update only `status` in `matches`. There is no user UPDATE on `resumes`: replacing a CV means deleting the old row and file, then inserting the new one (its matches cascade).
- The secret key in `.env` is the new `sb_secret_...` format. If the installed `supabase-py` does not accept it, tell me rather than working around it.
- `matches.revealed_at` (blind mode) is writable by the recruiter like `status`. Backend upserts never send `status` or `revealed_at`, so re-scoring keeps both.

## Code style

Type hints on every function. Small functions, one job each. Network clients (Groq, Supabase, embedder) sit behind a small class so tests can pass a fake. Catch specific exceptions, never bare `except`. Comments only for a reason the code cannot show. No unused options or speculative abstractions.

## The code-improver agent

You run it at the **end of every block**, with the scope the block prompt names, after my manual tests pass and their fixes are committed. Do not run it at other times unless I ask. Never use it in place of the self-review.

1. Call it in REVIEW mode. Show me its full report, unshortened.
2. Ask which IDs to apply and end your turn. **This is the only time you ask permission to edit code.**
3. After I answer, call it again with `APPLY: <those IDs>` and paste those suggestions in full, since it does not remember its first run.
4. Run ruff and the tests, re-check the flows it names under "Manually re-check", then follow the commit protocol with message `refactor: code review fixes (block N)`.

If it finds nothing worth changing, say so and move on to the tag.
