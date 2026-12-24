# Block 1: environment, database layer, login with roles

Follow `CLAUDE.md`. Do only the step I name, then stop at its checkpoint. After writing each file, review your own code as described under "Self-review" in `CLAUDE.md`, and fix what you find before moving on.

Result of the block: `uv run talentmatch doctor` passes, people can sign up as a Recruiter or a Candidate, log in, land on the right dashboard, and two demo accounts exist.

---

## Step 1.1: Environment, git and `doctor`

This folder is partly set up. **Look before you create.** Report which of these exist: `.git`, `.venv`, `pyproject.toml`, `uv.lock`, `.python-version`, `.gitignore`, `.env.example`, `CLAUDE.md`, `docs/`, `.claude/`, `prompts/`, `scripts/`, `src/`, any Python code. Keep what works. Do not open `.env`; it exists and holds real keys.

Then run only what is missing, explaining each command in one line:

```
uv init --package --name talentmatch --python 3.13 .
uv venv --python 3.13
.venv\Scripts\activate
uv add streamlit supabase groq fastembed pydantic pydantic-settings pymupdf python-docx httpx numpy
uv add --dev pytest ruff
git init
git branch -M main
```

`uv init` fails if `pyproject.toml` exists, so skip it in that case. It must not overwrite the existing `.gitignore`, `.python-version` or `CLAUDE.md`; if it changed any of them, tell me and restore my version.

Git refuses to commit until it knows who I am. Check `git config user.name` and `git config user.email`. If either is empty, ask me for the values, then run:

```
git config --global user.name "<my name>"
git config --global user.email "<my GitHub email>"
```

Create the folders from the layout in `CLAUDE.md`. Create files only in the step that needs them.

Also:

- `.gitignore`: it already ignores `.env`. Add `.claude/settings.local.json` and `.cache/` if missing. Show me the final file.
- `config.py`: a `pydantic-settings` class reading `.env` with `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_SERVICE_ROLE_KEY`, `GROQ_API_KEY`, `GROQ_MODEL`, and optional `DEMO_RECRUITER_PASSWORD`, `DEMO_CANDIDATE_PASSWORD`. Use `SecretStr` for every key and password. A missing required key fails with a message naming the variable. One cached `get_settings()`.
- `pyproject.toml`: script entry `talentmatch = "talentmatch.cli:main"`; ruff line length 100 with rules `E,F,I,UP,B,SIM`; pytest `testpaths = ["tests"]`.
- `uv run talentmatch doctor` prints OK or the error for each check, never a key:
  1. Settings load.
  2. Anon key: `GET {SUPABASE_URL}/auth/v1/settings` with header `apikey` returns 200, and `mailer_autoconfirm` is true (if false, say: turn off "Confirm email" in the dashboard).
  3. Secret key: a service-role client can read one row from `profiles` and sees the storage bucket `resumes`. The key is the new `sb_secret_...` format; if the installed `supabase` package rejects it, say so with the exact error and stop.
  4. Groq: the models list contains `GROQ_MODEL`. Do not run a completion (it costs daily quota).
  5. Embeddings: `fastembed` loads `BAAI/bge-small-en-v1.5` and returns 384 numbers for one sentence. Report the load time.

  Check each response shape against the live reply rather than assuming it.

**Self-review:** check all of this step's code and tell me what you found.

**Checkpoint:** Show the `doctor` output and prove `.env` is ignored with `git check-ignore .env`. Then commit protocol, message `chore: set up project environment`. The files from the kit (`CLAUDE.md`, `docs/`, `.claude/`, `prompts/`, `scripts/`, `.gitignore`, `.env.example`, `.python-version`) go in this first commit.

After the commit, tell me how to create an empty GitHub repository named `talentmatch`, then ask before running:

```
git remote add origin <my-repo-url>
git push -u origin main
```

---

## Step 1.2: Database layer

Read `docs/schema.md` first. Code must fit the database as it is.

**`db/client.py`, the user's client.**

- `get_user_client(state)` returns one Supabase client per browser session. `state` is `st.session_state` in the app and a plain dict in tests, so this module does not import Streamlit. Build the client with the anon key. Never create a module-level user client.
- `sign_up(state, email, password, full_name, role)` calls `auth.sign_up` with `options={"data": {"role": role, "full_name": full_name}}`. Do **not** insert into `profiles`; the database trigger does it. `role` must be `recruiter` or `candidate`.
- `sign_in(state, email, password)`, `sign_out(state)` (also clears this module's keys from `state`), `current_user(state)` returning `None` or a small `SessionUser(id, email, role, full_name)` read from `profiles`, cached in `state` until sign-out.
- Map Supabase auth errors to our own exceptions with plain messages: `InvalidCredentials`, `EmailTaken`, `WeakPassword`, `AuthError` (anything else, keeping the original message for the log only).

**`db/admin.py`, the service-role client.** Server-only, marked so at the top.

- One lazily created service-role client for the whole process (this one is not tied to a user, so sharing is fine).
- A small `AdminRepo` class that later steps fill in. For now: `ping()` used by `doctor`, and `create_user(email, password, role, full_name)` for the seed script (uses `auth.admin.create_user` with `email_confirm=True` and `user_metadata` `{role, full_name}`; if the user already exists, return without error).

**`db/data.py`, the only module pages use.**

- `Data(state)` wraps the user client and the `SessionUser`. A `require_role(role)` method raises `PermissionError` with a plain message. Later steps add methods; each method that belongs to one role calls `require_role` first. This is on top of RLS, not instead of it.
- For now: `profile()` and `update_full_name(name)`.

**Tests** with a fake Supabase client (no network):

- two different `state` dicts get two different client objects; the same `state` gets the same one
- `sign_up` sends the role and name as metadata and never touches `profiles`
- an invalid role is refused before any network call
- each auth error maps to the right exception
- `require_role` refuses the wrong role
- a test that scans every file under `app/` and fails if any of them imports `talentmatch.db.admin`. Pages must never reach the service-role client.

**Self-review:** check all of this step's code and tell me what you found.

**Checkpoint:** tests pass. Show me the public functions of the three modules in one short list. Commit message `feat: database access layer`.

---

## Step 1.3: Login pages, routing and demo accounts

**Theme.** `.streamlit/config.toml` with a dark base theme. `ui/theme.py` with one `apply_theme()` that injects a small CSS block (font, card style, badge classes `badge-apply`, `badge-stretch`, `badge-skip`) used later. Keep it short now.

**`ui/auth.py`.**

- `require_login()` returns the `SessionUser` or sends the visitor back to the login page.
- `require_role(role)` also blocks the wrong role with a clear message and a button to their own dashboard.
- `sidebar_account()` shows name, role and a Log out button.

**`app/Home.py`.**

- Use `st.navigation` and `st.Page` so the sidebar shows only the pages a visitor may use: logged out sees Login; a candidate sees their dashboard; a recruiter sees theirs.
- Logged out: two tabs, Log in and Sign up.
  - Sign up: full name, email, password, confirm password, role chosen as two clear options (Recruiter / Candidate) with a one-line description each. Check that the passwords match and are at least 8 characters before calling `sign_up`. With email confirmation off, sign-up returns a session: go straight to the dashboard.
  - Log in: email and password.
  - Show the friendly message from each exception. Never show a raw stack trace.
- Logged in: route to the right dashboard.

**Dashboards.** `app/pages/candidate.py` and `app/pages/recruiter.py`: each calls `require_role`, then shows a placeholder card ("Your dashboard is coming in Block 3 / Block 4") and `sidebar_account()`.

**Seed script, `seed/create_demo_users.py`.** Creates `demo-recruiter@talentmatch.dev` (Recruiter, "Demo Recruiter") and `demo-candidate@talentmatch.dev` (Candidate, "Demo Candidate") through `AdminRepo.create_user`. Passwords come from `DEMO_RECRUITER_PASSWORD` and `DEMO_CANDIDATE_PASSWORD`. If either is missing, name it and stop. Never generate or print a password. Running it twice is safe.

Commands to give me:

```
uv run python seed/create_demo_users.py
uv run streamlit run app/Home.py
```

**Tests:** the routing decision (logged out / candidate / recruiter → which pages) as a pure function, tested without Streamlit.

**Self-review:** check all of this step's code and tell me what you found.

**Checkpoint:** give me this manual test list and wait for my results:

1. Sign up as a new Candidate → lands on the candidate dashboard.
2. Log out, sign up as a new Recruiter → lands on the recruiter dashboard.
3. In the Supabase dashboard, Table Editor → `profiles`: both rows exist with the right roles.
4. As the recruiter, the sidebar shows no candidate page. Typing the candidate page URL shows the wrong-role message.
5. Wrong password → friendly message. Same email twice → "already registered" message.
6. The seed script creates both demo accounts, and running it again changes nothing.
7. Two browsers (or one normal and one private window) logged in as different users stay separate.

After I confirm, commit message `feat: sign-up, login and role routing`. Then ask before running `git tag block-1` and `git push --tags`.
