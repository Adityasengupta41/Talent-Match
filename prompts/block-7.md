# Block 7: demo data, evaluation and deploy

Follow `CLAUDE.md`, including "How a block runs": do the whole block, step by step, and stop only where that section says. After writing each file, review your own code as described under "Self-review" in `CLAUDE.md`, and fix what you find before moving on.

Result of the block: the app is **live on Render**, with demo accounts that show every feature in two minutes, a measured **evaluation** against my own expected rankings, CI on every push, and a production setup that fits the 512 MB free server.

My other project, `C:\Users\KIIT\yt_rag_project`, already runs on Render's free plan. Its `render.yaml` and `.github/workflows/ci.yml` are a working pattern for uv on Render and GitHub Actions; read them (read only, change nothing there) and reuse what fits. That project is FastAPI; this one is Streamlit, so the start command and health path differ.

---

## Step 7.1: Evaluation against my expected rankings

Needs `seed/expected.md` (my own top 3 for each JD). If it is missing or doesn't name files that exist in `seed/resumes/`, stop and ask me. **Never write or edit `expected.md` yourself:** it is the independent answer key.

`talentmatch evaluate` (offline from Supabase; parsed profiles come from `.cache/parsed/`, so a repeat run costs no Groq quota):

- For each JD in `seed/jds/`, rank every resume in `seed/resumes/` (not `seed/adversarial/`, not `seed/private/`).
- Report per JD and overall:
  - **overlap@3**: how many of my top 3 are in the system's top 3
  - **hit@5**: whether my #1 pick is in the system's top 5
  - **NDCG@5**, using my order as graded relevance (my #1 = 3, #2 = 2, #3 = 1)
  - for each of my picks the system ranked outside its top 3: its rank, score, and the component that pulled it down
- Write `docs/evaluation.md`: date, `SCORING_VERSION`, `HEALTH_VERSION`, how the numbers are computed (two sentences each), the tables, and an honest "what this does and doesn't show" paragraph: a small hand-made set; the answer key was prepared by the same assistant that wrote the sample resumes and reviewed by me, so it is a sanity check, not independent proof. Suggest how a stronger evaluation would work (real, consented resumes judged by recruiters who didn't build the system).

**Tests:** the three metrics on tiny hand-built rankings with known answers; a missing `expected.md` gives a clear message.

**Checkpoint:** show the evaluation tables. **My decision:** if overlap@3 is weak for a JD, propose at most two specific changes (with the evidence for each) and wait for me to choose. Don't change scoring without my yes. Commit message `feat: evaluation against expected rankings`.

---

## Step 7.2: Demo data loader

`seed/load_demo.py`, safe to run any number of times:

1. Demo accounts exist (reuse `seed/create_demo_users.py`).
2. The demo recruiter owns one job per file in `seed/jds/` (reuse `seed/create_demo_jobs.py`). Make the **nurse** job (or the third JD) **blind**, so the demo shows blind mode.
3. Bulk-upload `seed/resumes/` to each job, plus `seed/adversarial/` to the first job, through the same code path as the recruiter page (`process_resume`, pacing, parse cache). Files already uploaded to that job are skipped by hash.
4. The demo candidate uploads one CV from `seed/resumes/` (pick one that fits one job well and another poorly) and applies to two jobs.
5. Score everything (`score_job` per job, `score_resume` for the demo candidate).

Pacing: print progress and a realistic estimate up front (about 1 new parse a minute, see `CLAUDE.md`). Stop cleanly if the daily Groq limit is hit, and say how to resume (running it again continues where it stopped).

`--reset` deletes only rows and files owned by the two demo accounts, after printing exactly what it will delete and asking for `yes` in the terminal. It never touches other accounts.

**Checkpoint:** run it (no `--reset`) and show the summary: jobs, resumes per job, flags found, LLM calls and tokens used. Commit message `feat: demo data loader`.

---

## Step 7.3: Production setup

- **`.streamlit/config.toml`:** headless server, `maxUploadSize = 5` (MB), usage stats off, XSRF protection on, the existing theme kept.
- **Logging:** one `logging` setup at start-up, level INFO. A filter that masks emails, phone numbers and anything that looks like a key. Never log resume text, quotes or names: log resume and job ids only. A test that runs the pipeline with a fake CV and checks the captured logs for its email, phone and name.
- **Model warm-up:** `talentmatch warmup` downloads the fastembed model into a folder inside the project (set `FASTEMBED_CACHE_PATH` or the library's equivalent; check the installed version) so the build, not the first visitor, pays for the download.
- **Memory:** measure peak memory locally for: app start, one CV processed, one job scored. Report the numbers. Target: well under 450 MB. If over, find the cause before Step 7.4.
- **`render.yaml`:** web service, free plan, region `singapore` (closest to India), uv build like my ytrag project with `uv run --no-sync talentmatch warmup` added to the build, start `uv run --no-sync streamlit run app/Home.py --server.port $PORT --server.address 0.0.0.0`, health check `/_stcore/health`, every secret as `sync: false`, and the same `UV_PYTHON_INSTALL_DIR` trick.
- **CI, `.github/workflows/ci.yml`:** on push: uv sync, ruff, pytest. Tests already block the network; the real-model calibration test must skip cleanly in CI.
- **`talentmatch smoke <url>`:** waits up to 120 s for a cold start, then checks `/_stcore/health` returns 200 and the page HTML loads. Prints OK or the failure.

**Checkpoint:** show the memory numbers, a local run of `talentmatch smoke http://localhost:8501`, and the CI file. Commit message `chore: production setup for Render`.

---

## Step 7.4: Deploy (with me)

1. If no GitHub remote exists, tell me how to create an empty **private** repository named `talentmatch`, then ask before `git remote add origin <url>`. Ask before pushing. Wait until CI passes on GitHub; if it fails, fix it (commit protocol) and push again with my yes.
2. Give me click-by-click steps for Render: New → Blueprint → this repository → enter each secret from my `.env` by hand (list the names; never print values). Wait for me to say it's live and give you the URL.
3. Give me the Supabase steps: Authentication → URL Configuration → Site URL = the Render URL. If my plan offers **leaked password protection** (Authentication → Policies or Passwords), tell me where to switch it on; if not, say it's a paid feature and move on.
4. Run `talentmatch smoke <render-url>` and show the result.
5. Run `seed/load_demo.py` against the live database only if it wasn't already run in 7.2 (it's the same Supabase project), and confirm the demo accounts see their data.

**Checkpoint:** live smoke test passes. Commit message `docs: deployment notes` (add a short `docs/deploy.md` with the steps above, minus anything secret).

---

## Block end

1. **Manual tests on the live site.** Give me this list in one message and wait for my results. Fix anything that fails (commit protocol, message `fix: block 7 live fixes`).
   - Open the live URL on my phone and on my laptop. Note the cold-start time after 15+ minutes idle.
   - Log in as the demo recruiter: three jobs, candidates ranked, the adversarial CVs flagged, the blind job hides identities.
   - Log in as the demo candidate: jobs ranked, tips, applied tags, health card.
   - Sign up a brand-new candidate on the live site, upload a CV, see matches.
2. **Code review.** Run the code-improver agent with scope `deploy`, as described in `CLAUDE.md`.
3. **Tag and push.** Ask before `git tag block-7`, then ask before `git push` and `git push --tags`.
