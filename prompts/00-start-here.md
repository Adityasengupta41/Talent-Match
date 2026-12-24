# Start here

Eight block prompts, a code-improver agent, and the files that enforce your rules.

| File | What it does |
|---|---|
| `CLAUDE.md` | Project rules, including "How a block runs". Claude Code reads it at the start of every session. |
| `docs/schema.md` | The Supabase database exactly as it exists. Code must fit it, never change it. |
| `.claude/settings.json` | File edits and routine commands run without asking. **Commits, tags, pushes and `git remote add` always ask.** `.env` can't be read. |
| `.claude/agents/code-improver.md` | The deep reviewer. Claude Code runs it at the end of every block; its suggestions are applied only for the IDs you approve. |
| `prompts/block-1.md` … `block-8.md` | The build, one prompt per block, with checkpoints inside. |
| `scripts/check_env.py` | Live test of every key in `.env`. |

## Where things stand

| Block | What you finish with | Status |
|---|---|---|
| 1 | Environment, `doctor`, sign-up and login with roles, demo accounts | ✅ done, tagged `block-1` |
| 2 | The engine: parsing with evidence, exact/alias/phrase matching, scores, verdicts, tips, pipeline, `rank` | 2.1–2.3 ✅ · **2.4 next** |
| 3 | Candidate dashboard: upload, profile, ranked jobs, apply | |
| 4 | Recruiter dashboard: jobs, editable rubric and aliases, bulk upload, top 3–5, shortlist, CSV | |
| 5 | Resume Health: hidden text, prompt injection, keyword stuffing, readability, parse confidence | |
| 6 | Blind mode: hidden identities, recorded reveals | |
| 7 | Evaluation, demo data, production setup, live on Render | |
| 8 | README, docs, interview notes, demo script, `v1.0` | |

## How to run a block

Open Claude Code in `C:\Users\KIIT\talentmatch` and type:

```
Read prompts/block-2.md and do the whole block.
```

(For Block 2, it starts at Step 2.4 by itself, because the file says so.)

What happens then, as `CLAUDE.md` describes:

1. It works through every step without waiting. File edits and routine commands don't ask.
2. At each **checkpoint** it shows a short report and asks **"Commit these files? (yes / no)"**. After your yes it commits and carries on.
3. It stops only for: commit, tag and push questions; things marked **my decision**; blockers; and the **manual test list** at the end of the block.
4. **Block end:** your manual tests → the code-improver review (you pick which suggestions to apply; that is the only time it asks to edit code) → tag → push.

Between blocks, type `/clear`. If Claude Code says its context is getting full mid-block, type `/compact`.

To stop it mid-way: **Esc**. To carry on: "Continue the block from where you stopped."

## Code reviews (automatic at each block end)

| Block | Scope | What it traces |
|---|---|---|
| 2 | `match` | profile + rubric → embeddings → scores → batched LLM text → `matches` |
| 3 | `parse` | upload → storage → text → LLM schema → evidence → stored profile |
| 4 | `access` | roles, sessions, data layer, what each role can see, signed URLs |
| 5 | `health` | hidden text, injection, readability, what reaches the LLM, flags on pages |
| 6 | `access` | the above plus blind mode and reveals |
| 7 | `deploy` | build, cold start, 512 MB, providers failing, logs |
| 8 | `full` | everything |

## Work only you can do

| When | Task |
|---|---|
| **Before Step 2.4** | ✅ Done: `seed/jds/` (3 JDs), `seed/resumes/` (18 made-up CVs) and `seed/expected.md` (the answer key, prepared by Claude at your request with reasons in its Notes). **Skim the 9 picks and change any you disagree with** before Step 2.4. |
| Each block end | The manual tests (5–15 minutes). |
| Step 7.4 | Create the GitHub repo; click through Render and Supabase settings; paste secrets into Render. |
| Step 8.1 | Take the screenshots it lists. |
| Block 8 end | Record the demo video; decide on licence and public repo. |

Never put passwords in chat or in a prompt. Type them only into the app or the Render dashboard.

## If a step goes wrong

| You want to | Command Prompt |
|---|---|
| See what changed | `git status` then `git diff` |
| Undo uncommitted changes in one file | `git restore path\to\file.py` |
| See past commits | `git log --oneline` |
| Undo the last commit but keep the code | `git reset --soft HEAD~1` |
