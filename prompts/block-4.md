# Block 4: recruiter dashboard

Follow `CLAUDE.md`, including "How a block runs": do the whole block, step by step, and stop only where that section says. After writing each file, review your own code as described under "Self-review" in `CLAUDE.md`, and fix what you find before moving on.

Result of the block: a recruiter posts any job description, checks and edits the rubric the system drafted, bulk-uploads resumes, and sees the top 3–5 candidates with a score, a skill gap, evidence and a 2–4 line verdict. They can shortlist and export the ranking.

Same visual style as the candidate dashboard. Pages call `db/data.py` and `core/pipeline.py` only.

---

## Step 4.1: My jobs, and creating or editing a job

**`db/data.py`, recruiter methods** (each starts with `require_role("recruiter")`): `my_jobs()` (with candidate count per job), `create_job(...)`, `update_job(job_id, ...)`, `set_job_open(job_id, is_open)`.

**My jobs** on `app/pages/recruiter.py`: a list of my jobs with title, open or closed, number of candidates and date, plus a **New job** button. Clicking a job opens its results (Step 4.3) or its edit form.

**Create or edit a job.**

1. Title, company, location, and a large box for the JD text.
2. **Draft rubric** runs `parse_job` (one LLM call) and fills an editable form:
   - must-have and nice-to-have skills, where the recruiter can add, remove, or move a skill between the two lists
   - each skill's aliases (the other names that count as the same skill), editable as a short comma-separated list
   - minimum years of experience, required education level, deal-breakers
3. Weight sliders for skills, experience and education. Normalise them to 1.0 automatically and show the result as percentages. A Reset button restores 50 / 30 / 20.
4. A disabled "Blind mode (coming soon)" checkbox. It is wired up in a later block.
5. **Save** stores the job and rubric with the user client, then runs `score_job`.

If `parse_job` fails, let the recruiter fill the rubric by hand instead of blocking them.

**Tests:** weight normalisation and the skill-list editing rules as pure functions; a candidate calling any recruiter method gets `PermissionError`.

**Self-review:** check all of this step's code and tell me what you found.

**Checkpoint:** commit message `feat: recruiter jobs and editable rubric`. Its manual tests go in the block-end list.

---

## Step 4.2: Bulk upload for a job

**`db/data.py`:** `upload_bulk_file(job_id, data, ext) -> path` (path in the recruiter's own folder), `insert_bulk_resume(job_id, path, sha256) -> resume_id` (`candidate_id` null, `job_id` set), `my_bulk_hashes(job_id)`.

**Flow** on the job page:

1. Upload up to 30 PDF or DOCX files at once.
2. For each file: check type and size; skip it if its hash is already in this job ("duplicate"); upload; insert the row; run `process_resume`.
3. Respect the Groq limits in `CLAUDE.md`. One resume parse uses about 3,900 tokens, so the **token** limit (8,000 per minute) binds first: about 1 parse a minute under a 7,000-token rolling cap, and roughly 50 a day. Process files one by one and pace by both requests and tokens (track the tokens each reply reports; stay under about 7,000 per rolling minute and 10 requests per minute). Files already parsed (same hash) cost nothing. Before starting, show how many new parses it needs and a realistic time estimate (for example "18 new resumes, about 18 minutes"). If the daily limit runs out, stop cleanly, keep what finished, and say how many files are left.
4. Show a results table: file name → added / duplicate / failed (with the reason, such as "scanned PDF, no text").
5. Run `score_job` once at the end, not once per file.

**Tests:** duplicate detection; pacing (with a fake clock and fake token counts, 12 new files never exceed 10 calls or 7,000 tokens in any rolling minute); one failed file does not stop the rest; `score_job` runs once per batch.

**Self-review:** check all of this step's code and tell me what you found.

**Checkpoint:** bulk upload the resumes from `seed/resumes/` to one job: show the results table, then upload the same files again and show they are all duplicates. Commit message `feat: recruiter bulk upload`.

---

## Step 4.3: Results, shortlist and export

**`db/data.py`:** `job_matches(job_id)` and `set_match_status(match_id, status)`. Also `cv_link(resume_id)`: first read the resume through the **user** client (RLS decides whether this recruiter may see it), and only if that succeeds ask `db/admin.py` for a signed URL that lasts 5 minutes. This is the only place `data.py` touches the admin module.

**Results page for one job.**

- A selector for how many top candidates to show: 3, 4 or 5 (default 5).
- Each top candidate is a card with:
  - name, or "Candidate #n" when no name was found
  - score and label badge
  - a small bar for each component (skills, experience, education) and the must-have penalty if any
  - skill gap: missing must-haves in red, missing nice-to-haves in amber
  - matched skills; clicking one shows the evidence quote
  - the 2–4 line verdict
  - a source tag: "Applied via TalentMatch" or "Uploaded by you"
  - a **Shortlist** toggle (sets `status` to `shortlisted`, or back to `new`)
  - a **View CV** link through `cv_link`
- Below the cards: a compact table of every other candidate, sortable by score.
- **Download CSV** of the full ranking: rank, name, score, label, components, missing must-haves, status, source.
- **Re-score** button that runs `score_job` again (after a rubric edit, for example). Shortlists survive re-scoring.

**Empty states:** no jobs yet; a job with no candidates (point to bulk upload, and say applicants appear here automatically); every candidate below 50 (suggest checking whether the must-haves are too strict).

**Tests:** CSV columns and order; the name fallback; `cv_link` never calls the admin module when the user-client read returns nothing; `set_match_status` sends only `status`.

**Self-review:** check all of this step's code and tell me what you found.

**Checkpoint:** commit message `feat: recruiter results, shortlist and export`.

---

## Block end

1. **Manual tests.** Give me this list in one message and wait for my results. Fix anything that fails (commit protocol, message `fix: block 4 manual test fixes`).
   - Create a job from each sample JD, edit a rubric and its aliases, change weights, close and reopen a job; a candidate sees new open jobs ranked and closed ones disappear.
   - Full flow: recruiter posts a job → candidate uploads a CV and applies → recruiter sees them ranked with a verdict.
   - A candidate who did **not** apply never appears for the recruiter.
   - Shortlist someone, press Re-score, the shortlist is still there.
   - View CV opens the file; the link stops working after 5 minutes.
   - The CSV opens in Excel with the right columns.
   - A second recruiter in a private window sees none of the first recruiter's jobs or candidates.
   - For each sample JD, compare the top 3 with `seed/expected.md`.
2. **Code review.** Run the code-improver agent with scope `access`, as described in `CLAUDE.md`.
3. **Tag and push.** Ask before `git tag block-4`, then ask before `git push` and `git push --tags`. If no GitHub remote exists yet, tell me how to create an empty private repository named `talentmatch` and ask before `git remote add origin <url>`.
