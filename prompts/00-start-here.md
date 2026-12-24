# Start here

This kit has four block prompts, a code-improver agent, and the files that enforce your rules. Blocks 5–8 (Resume Health, blind mode, deploy, README) come later.

| File | What it does |
|---|---|
| `CLAUDE.md` | Project rules. Claude Code reads it at the start of every session. |
| `docs/schema.md` | The Supabase database exactly as it exists. Code must fit it, never change it. |
| `.claude/settings.json` | Makes Claude Code ask you before `git add`, `commit`, `push` and `tag`, and blocks it from reading `.env`. |
| `.claude/agents/code-improver.md` | The deep pipeline reviewer. It runs only when you start it. |
| `prompts/block-1.md` to `block-4.md` | The build, split into small steps. |
| `scripts/check_env.py` | Live test of every key in `.env`. |

## Already done

- Supabase project `talentmatch`: 5 tables, row-level security, the `resumes` file bucket, and the sign-up trigger. Tested with 13 checks.
- `.env` with all five keys, checked for format. `.gitignore`, `.env.example`, `.python-version`.

## Set up once

1. In the Supabase dashboard, check that **Authentication → Sign In / Providers → Email → "Confirm email"** is off.
2. Add two demo passwords of your own to `.env`. They go in the README later, so never reuse a real password:

```
DEMO_RECRUITER_PASSWORD=
DEMO_CANDIDATE_PASSWORD=
```

3. Run the live key check from the project folder. Every line should say `works`:

```
uv run --with python-dotenv --with httpx scripts/check_env.py
```

## How to run a step

Open Claude Code in `C:\Users\KIIT\talentmatch` and type:

```
Read prompts/block-1.md and do Step 1.1 only. Stop at the checkpoint.
```

When a step is committed, type `/clear`, then start the next one. A clean context per step keeps Claude Code focused.

Stay in the default permission mode. If you press Shift+Tab into "accept edits", file changes stop asking, including the code-improver's.

## Two kinds of review

| | Self-review | code-improver agent |
|---|---|---|
| Who starts it | Claude Code, after every file it writes | Only you |
| Looks at | The code it just wrote | A whole pipeline across many files |
| Catches | Slips, wrong function names, missed cases | Files that are each fine but wrong together |
| Changes code | Yes, its own mistakes | Only the suggestions you approve |

### When to run the agent

Three planned runs are enough for blocks 1–4:

| Run | When | Type this | Why then |
|---|---|---|---|
| 1 | After Step 2.4, before 3.1 | `@agent-code-improver REVIEW match` | Parsing, embeddings, scoring and the LLM meet for the first time. Wrong numbers here spread everywhere. |
| 2 | After Step 3.2, before 4.1 | `@agent-code-improver REVIEW parse` | Real uploads, storage and CV replacement now run end to end. |
| 3 | After Step 4.3 | `@agent-code-improver REVIEW access` | Both roles exist. Last check that nobody sees anybody else's data. |

Run it at other times only if one of these is true:

- **A score looks wrong but every file looks right.** For example, a strong candidate lands in "Skip", or a recruiter sees someone who never applied.
- **One change touched three or more files in `src/talentmatch/`,** or changed what one file passes to another.
- **You changed the scoring rules** (weights, thresholds, the must-have penalty). Use `REVIEW match`.

Do not run it for a syntax error, a ruff warning, a failing test with a clear message, a change to one file, or after every step.

**Before a run:** commit your work, make sure the tests pass, and type `/clear`.
**After a run:** reply with the IDs you want, such as `S1, S3`. Then click through the flow it names under "Manually re-check".

## The four blocks

| Block | You finish with |
|---|---|
| 1 | Project set up, `talentmatch doctor` passes, sign-up and login with roles, demo accounts |
| 2 | The engine: any resume and any JD give a score, label, skill gap, evidence, verdict and tip |
| 3 | Candidate dashboard: upload a CV, see every open job ranked, apply |
| 4 | Recruiter dashboard: post a job, edit the rubric, bulk upload, see the top 3–5 with verdicts |

## Work only you can do

**Sample data, before Block 2 Step 2.4, about 45–60 minutes.** Put these in `seed/`:

- `seed/jds/`: 3 job descriptions from different fields, for example Data Scientist, Sales Executive and Staff Nurse. Real public postings are fine, saved as `.txt`.
- `seed/resumes/`: 15–20 resumes as PDF or DOCX, spread across those fields, with a range from strong to weak fits for each job. Use your own CV and made-up resumes. Do not use friends' real resumes without their permission: they contain personal data.
- `seed/expected.md`: for each JD, the 3 resumes you would shortlist, in order. You decide this yourself, before seeing the system's ranking. It is how you will know if the scoring is any good.

## If a step goes wrong

| You want to | Command Prompt |
|---|---|
| See what changed | `git status` then `git diff` |
| Undo uncommitted changes in one file | `git restore path\to\file.py` |
| See past commits | `git log --oneline` |
| Undo the last commit but keep the code | `git reset --soft HEAD~1` |
