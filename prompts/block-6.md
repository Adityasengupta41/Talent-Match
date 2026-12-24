# Block 6: Blind mode

Follow `CLAUDE.md`, including "How a block runs": do the whole block, step by step, and stop only where that section says. After writing each file, review your own code as described under "Self-review" in `CLAUDE.md`, and fix what you find before moving on.

Result of the block: a recruiter can switch any job to **blind screening**. Names, contact details, links and colleges are hidden on the results page, in the verdicts, in quotes and in the CSV, until the recruiter shortlists a candidate and presses **Reveal**. Each reveal is recorded and cannot be undone. Candidates see that the job screens blind.

**The recruiter is in charge of the switch.** Blind screening is **off by default** and is chosen per job. The recruiter can switch it on, switch it off (one confirmation, since identities become visible) and switch it on again (unrevealed candidates are hidden again) as often as they like. What can't be undone is a single **Reveal**: that is recorded permanently, by design, as an honest audit trail.

Two facts to keep straight (they are also the interview answers):

1. **Scores never used identity.** Scoring reads skills, years and education level only. Blind mode does not change a single score, and a test proves it.
2. **Blind mode is a screening aid, not a security boundary.** It removes identity from what the recruiter sees and from what the LLM writes, and records reveals in the database (`matches.revealed_at`, see `docs/schema.md`). A determined recruiter could still read `resumes.parsed` through the API. Say so honestly in the code comments and, later, the README.

The database already has what this block needs: `jobs.blind_mode`, and `matches.revealed_at` with a trigger that allows a reveal only while `status` is `shortlisted` and never lets it be undone. Do not change the database.

---

## Step 6.1: Redaction

**`core/blind.py`** (new), pure functions:

- `redact_profile(profile) -> CandidateProfile`: a copy with `personal` emptied (name, email, phone, links, location, colleges) and every quote and the summary scrubbed.
- `scrub(text, personal) -> str`: replaces, whole-word and case-insensitive:
  - the full name and each name part of 3+ letters
  - the email, phone (any spacing or dashes, with or without +91), and links
  - each college name, and its common short form when the parse gives one
  - gendered pronouns: he/she → they, him/her → them, his/her/hers → their/theirs (keep capitalisation)

  Replace identity with `[hidden]`. Never replace inside another word (a candidate named "Ram" must not change "programming").
- `pseudonym(match_id) -> str`: a stable label like `Candidate 7F3A` from the match id, so it does not change when scores move.

**The invariance test.** For every profile fixture in the tests and the parsed seed profiles in `.cache/parsed/`, `score(profile)` and `score(redact_profile(profile))` give exactly the same score, label and components. This is the proof that identity never affected a score.

**Tests:** each replacement rule; "Ram" vs "programming"; a phone written three ways; pronoun capitalisation; quotes that mention the college are scrubbed; pseudonyms are stable and distinct across 1,000 ids.

**Checkpoint:** show my own CV's profile before and after redaction, side by side (my CV is in `seed/private/`; show only on screen, never write it to a committed file). Commit message `feat: redaction for blind screening`.

---

## Step 6.2: Blind verdicts in the pipeline

- `inputs_hash` includes the job's `blind_mode`, so switching it regenerates that job's top-5 verdicts (still one batched call).
- When `blind_mode` is on, `write_verdicts` receives redacted profiles and scrubbed quotes, and the templates use the pseudonym. A test checks that no name, email, phone, link or college from the fixture reaches the LLM input.
- Backend upserts still never send `status` or `revealed_at`.

**Checkpoint:** commit message `feat: blind verdicts`.

---

## Step 6.3: Blind mode on the pages

**`db/data.py`:** `set_blind_mode(job_id, on)` (owner only) and `reveal(match_id)`. `reveal` sets `revealed_at` to now through the **user** client. Turn the database's refusal (not shortlisted) into a friendly message.

**Job form.** Replace the disabled "coming soon" checkbox with a real **Blind screening** switch and one line explaining it. Saving with a change runs `score_job`, which regenerates the verdicts.

**Results page for a blind job:**

- each card shows the pseudonym instead of the name, no contact details, no college, no links, and scrubbed quotes and verdicts
- **View CV** is hidden until revealed (the file itself shows identity)
- on a **shortlisted** card only: a **Reveal identity** button with a confirm step ("This is recorded and can't be undone"). After reveal: the real name, the CV link, and "Revealed on <date>".
- un-shortlisting keeps a revealed candidate revealed (the database guarantees it; the page just reflects it)
- the CSV uses pseudonyms and leaves contact columns empty for unrevealed candidates
- a banner at the top: "Blind screening is on: identities are hidden until you shortlist and reveal."

**Switching blind mode off** on a job with candidates asks for confirmation, since every identity becomes visible.

**`cv_link`** refuses for an unrevealed candidate on a blind job.

**Candidate page.** Jobs with blind screening show a small badge: "Blind screening: the recruiter sees your skills first, your name only if you're shortlisted."

**Tests** (AppTest and pure functions): render a blind job's results with a fixture whose name, email, phone and college are distinctive, then search the whole page output and the CSV for each of them; none may appear for unrevealed candidates. Reveal on a non-shortlisted match shows the friendly message. `cv_link` refuses before reveal.

**Checkpoint:** commit message `feat: blind mode on the recruiter and candidate pages`.

---

## Block end

1. **Manual tests.** Give me this list in one message and wait for my results. Fix anything that fails (commit protocol, message `fix: block 6 manual test fixes`).
   - Switch a job to blind: names, emails, colleges and CV links disappear from cards, verdicts and the CSV.
   - Try Reveal on a candidate who is not shortlisted: refused politely.
   - Shortlist, Reveal: name and CV link appear, with the date. Un-shortlist: still revealed.
   - A new job starts with blind screening **off**.
   - Switch blind mode off: confirmation, then everyone is visible. Switch it on again: unrevealed candidates are hidden again. Repeat once more to be sure it never gets stuck.
   - As a candidate, the blind badge shows on that job.
2. **Code review.** Run the code-improver agent with scope `access`, as described in `CLAUDE.md`.
3. **Tag and push.** Ask before `git tag block-6`, then ask before `git push` and `git push --tags`.
