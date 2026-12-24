# Block 8: README, docs, demo and release

Follow `CLAUDE.md`, including "How a block runs": do the whole block, step by step, and stop only where that section says. After writing each file, review your own code as described under "Self-review" in `CLAUDE.md`, and fix what you find before moving on.

Result of the block: a repository a recruiter or interviewer can understand in two minutes and trust in ten: a sharp README with the live link and demo logins, honest measured results, clear docs on how matching, Resume Health, blind mode and security work, interview notes, a demo-video script, a final polish pass, and a `v1.0` release.

Writing rules for every document in this block:

- **Every claim must be true of the code as it is.** Before writing a number (test count, evaluation score, memory use, token cost), get it by running something, and say where it came from. No "blazing fast", "state of the art" or other adjectives without a measurement.
- **Plain, short sentences.** Explain each technical term the first time it appears.
- **Honest limits.** Free-plan limits, cold starts, a small hand-made evaluation set, and blind mode being a screening aid rather than a security boundary all belong in the docs.

---

## Step 8.1: README

`README.md`, in this order:

1. **Title and one line:** what it does, for whom.
2. **Live demo:** the Render URL; demo recruiter and demo candidate emails; for passwords write `<demo password: ask Adi>` (I'll decide whether to publish them); a note that the free server sleeps and the first load takes about a minute.
3. **Screenshots:** reference `docs/screenshots/` files. List the exact screenshots I must take (file name, which page, which demo account, what must be visible), and leave the image links in place. I'll add the files.
4. **What makes it different:** 5–6 bullets, each backed by the code: evidence for every skill; code makes every number; exact/alias/phrase matching with no loose guessing; Resume Health (hidden text, injection, readability); blind screening with recorded reveals; tamper-proof scores through row-level security.
5. **How matching works:** a short walk from upload to score, with the formula and labels.
6. **Architecture:** a Mermaid diagram (Streamlit pages → data layer / pipeline → Supabase (auth, Postgres with RLS, storage), Groq, fastembed), plus two sentences on why the service-role key never reaches a page.
7. **Results:** the evaluation table from `docs/evaluation.md`, test count from a real `pytest` run, and memory numbers from Step 7.3.
8. **Run it locally:** prerequisites, `.env` names (from `.env.example`), `scripts/check_env.py`, `talentmatch doctor`, `streamlit run`, `pytest`.
9. **Project structure:** a short tree with one line per folder.
10. **Limits and next steps:** honest limits; next steps from my original idea list (JD quality checker, tailored resume tips, Japanese rirekisho and JD support).

Add a CI badge for the GitHub Actions workflow.

**Checkpoint:** show the README rendered as plain text (headings and first lines of each section) and the screenshot list I must take. Commit message `docs: README`.

---

## Step 8.2: Deeper docs and interview notes

- **`docs/how-it-works.md`:** the full matching rules (normalisation, aliases and the tool guard, phrase threshold and why one-word names never match by similarity, learning skills, listed-not-demonstrated, education in progress), the evidence check, Resume Health checks and parse confidence, blind mode and reveal rules, the LLM budget and batching, caching by file hash and `inputs_hash`, and the security model (roles, RLS, backend-only writes, the 13 + 10 + 5 database checks run during the build).
- **`docs/interview-notes.md`:** 15 questions an interviewer is likely to ask about this project, each with a short answer **grounded in this code** (file and function names). Include at least:
  - Why not let the LLM give the score?
  - How do you know a skill is really on the CV?
  - Why did similarity alone fail, and what did you do instead? (Use the real calibration numbers.)
  - How do you stop a CV from manipulating the AI?
  - How do you avoid punishing a good candidate with an awkward PDF?
  - Does blind mode change scores? How do you know?
  - How do you stop one user seeing another's data?
  - How do you stay within Groq's free limits?
  - What would you change to serve 10,000 resumes a day?
  - What are the weakest parts of the system today?
- **`docs/demo-script.md`:** a 90-second screen-recording script with a shot list and the words to say: recruiter posts a JD → edits an alias → top 5 with evidence quotes → the injected CV caught → blind job: reveal after shortlist → candidate view with tips and the health card. Mark the one 10-second moment to make sure is clear (the injection catch).

**Checkpoint:** commit message `docs: how it works, interview notes, demo script`.

---

## Step 8.3: Polish and release check

- **UI pass:** consistent wording and capitalisation, page titles and icon, every empty state and error message reads as plain English, labels on every input, readable contrast on the dark theme. List what you changed.
- **Code pass:** remove dead code and unused dependencies; `pyproject.toml` gets a description and version `1.0.0`.
- **Secret check across all history:** search every commit (`git log -p`) for key patterns (`sb_secret_`, `sb_publishable_`, `gsk_`, `eyJhbGciOi`), for `.env`, and for anything under `seed/private/`. Report the result. If anything is found, stop and tell me; do not rewrite history yourself.
- **My decision:** licence (MIT, or none). Ask me.

**Checkpoint:** commit message `chore: polish for v1.0`.

---

## Block end

1. **Manual tests.** Give me this list in one message and wait for my results. Fix anything that fails (commit protocol, message `fix: block 8 fixes`).
   - Take the screenshots from Step 8.1 and put them in `docs/screenshots/`; then tell you, so you commit them.
   - Read the README on GitHub (after the push) on my phone: links, images and the Mermaid diagram all work.
   - Record the demo video from `docs/demo-script.md` (outside Claude Code).
2. **Code review.** Run the code-improver agent with scope `full`, as described in `CLAUDE.md`.
3. **Release.** Ask before `git tag v1.0`, then ask before `git push` and `git push --tags`. **My decision:** whether to make the repository public; before I do, remind me of the secret check result and that the demo passwords would become public if they are in the README.
