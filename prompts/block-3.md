# Block 3: candidate dashboard

Follow `CLAUDE.md`, including "How a block runs": do the whole block, step by step, and stop only where that section says. After writing each file, review your own code as described under "Self-review" in `CLAUDE.md`, and fix what you find before moving on.

Result of the block: a candidate uploads a CV, sees what the system understood, and sees every open job ranked with a score, a label, matched and missing skills with evidence, and a tip. They can apply in one click.

Pages call `db/data.py` and `core/pipeline.py` only. Never `db/admin.py` (a test from Step 1.2 enforces this).

---

## Step 3.1: CV upload and profile card

**`db/data.py`, candidate methods** (each starts with `require_role("candidate")`): `my_resume()`, `upload_my_file(data, ext) -> path` (path `<my user id>/<uuid>.<ext>`, using the user client's storage), `insert_my_resume(path, sha256) -> resume_id` (sends only the allowed columns from `docs/schema.md`), `delete_my_resume(resume_id)` (row and file).

**Upload flow on `app/pages/candidate.py`.** One active CV per candidate.

1. File picker for PDF or DOCX, at most 5 MB. Check type and size before uploading.
2. If the new file's hash equals the current CV's hash, say "This is the CV you already uploaded" and stop.
3. Upload the file and insert the new row.
4. Run `process_resume`. If it fails (for example `NoTextFound` for a scanned PDF, or `ParseFailed`), delete the **new** row and file, keep the old CV, and show a plain message on what to do.
5. Only after success, delete the old row and file (its matches go with it), then run `score_resume`.
6. Show progress with `st.status`: Uploading → Reading your CV → Understanding your skills → Scoring jobs → Done.

**Profile card.** What the system understood: name, years of experience, education level, titles, and skills as chips. Clicking a skill shows its quote and section from the CV. A short line under the card: "Wrong? Edit your CV and upload it again."

**Streamlit care.** Uploading must not re-run on every rerun: guard it with the file hash in `st.session_state`. Load the embedder once with `st.cache_resource`.

**Tests:** the upload decision logic as pure functions (same hash → no-op; failure keeps the old CV; success removes the old one), with fake data and pipeline objects.

**Self-review:** check all of this step's code and tell me what you found.

**Checkpoint:** commit message `feat: candidate CV upload and profile`. Its manual tests go in the block-end list.

---

## Step 3.2: Ranked jobs and apply

**`db/data.py`:** `open_jobs()`, `my_matches()`, `my_applications()`, `apply(job_id)`, `withdraw(job_id)`.

**Keep matches complete.** When the dashboard loads and some open job has no match for my CV yet (for example a job posted after my upload), call `score_resume` once, which scores only the missing or changed jobs and asks for tips only if my top 10 changed. Show a small "Updating your matches…" spinner while it runs.

**Job list.** Sorted by score, highest first. Each job is a card with:

- title, company, location
- score out of 100 and a label badge: Apply (green), Stretch (amber), Skip (grey)
- matched skills as chips; clicking one shows the quote from my CV that proves it
- missing skills, with must-haves highlighted
- the one-line tip
- an **Apply** button. After applying: an "Applied ✓" tag and a small Withdraw link. Applying calls `data.apply`, then `pipeline.on_application`.

**Filters** above the list: label (Apply / Stretch / Skip), "Applied only", and a search box on job title.

**Empty states:** no CV yet (point to the upload box), no open jobs, every job scored Skip (an encouraging line plus the most common missing must-have across all jobs).

**Look and speed.**

- Build the cards in `ui/cards.py` with the theme from `ui/theme.py`: clean spacing, rounded cards, badges, readable on a dark background. It should feel like a product, not a default Streamlit page.
- Cache read queries with `st.cache_data`, keyed by user id, with a short TTL. Clear the cache after an upload, an apply or a withdraw.

**Demo jobs, because the recruiter page comes in Block 4.** Write `seed/create_demo_jobs.py`: for each file in `seed/jds/`, run `parse_job` and insert an open job owned by the demo recruiter through `AdminRepo` (seed scripts may use the service role). Skip a JD whose title is already posted, so running it twice is safe. Run it yourself: `uv run python seed/create_demo_jobs.py`.

**Tests:** filtering and sorting as pure functions; the demo-jobs script skips titles already posted; applying twice does not create two applications (handle the unique-constraint error gracefully); the "missing match" check picks exactly the jobs without a current match.

**Self-review:** check all of this step's code and tell me what you found.

**Checkpoint:** run the demo-jobs script and show which jobs it posted. Commit message `feat: candidate job ranking and apply`.

---

## Block end

1. **Manual tests.** Give me this list in one message and wait for my results. Fix anything that fails (commit protocol, message `fix: block 3 manual test fixes`).
   - Run `uv run streamlit run app/Home.py`, then as a candidate: first upload; the same file again; a different CV; a scanned or image-only PDF; a `.txt` renamed to `.pdf`.
   - In the Supabase dashboard: `resumes` holds one row for me and the bucket holds one file in my folder.
   - Jobs ranked; open a skill's evidence; apply, withdraw, apply again; filters and search.
   - A second candidate in a private window sees only their own matches.
2. **Code review.** Run the code-improver agent with scope `parse`, as described in `CLAUDE.md`.
3. **Tag and push.** Ask before `git tag block-3`, then ask before `git push` and `git push --tags`. If no GitHub remote exists yet, tell me how to create an empty private repository named `talentmatch` and ask before `git remote add origin <url>`.
