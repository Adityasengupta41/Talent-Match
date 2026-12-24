# Database (Supabase project `talentmatch`)

Already created and tested. **Do not change it from code.** If something here blocks a step, stop and say so.

- URL: `https://fvqrbxoyvvrokfdhjkqj.supabase.co` (also in `.env` as `SUPABASE_URL`)
- Region: ap-south-1 (Mumbai)
- Every table has row-level security (RLS) on. The `anon` role has no table access at all; signed-in users have only the rights listed below. The service role (secret key) bypasses RLS.

## Tables

### profiles
| Column | Type | Notes |
|---|---|---|
| id | uuid PK | = `auth.users.id`, cascades on user delete |
| role | text | `recruiter` or `candidate` |
| full_name | text | default `''` |
| created_at | timestamptz | |

- Created by the trigger `on_auth_user_created` from sign-up metadata `{role, full_name}`. An unknown or missing role becomes `candidate`.
- Users: SELECT own row; UPDATE only `full_name`. Role can never change.

### jobs
| Column | Type | Notes |
|---|---|---|
| id | uuid PK | |
| recruiter_id | uuid | default `auth.uid()` |
| title | text | required |
| company, location | text | optional |
| raw_jd | text | required |
| rubric | jsonb | the parsed / edited `JobRubric` |
| weights | jsonb | default `{"skills":0.5,"experience":0.3,"education":0.2}` |
| blind_mode | bool | default false |
| is_open | bool | default true |
| created_at, updated_at | timestamptz | `updated_at` set by trigger |

- SELECT: open jobs, own jobs, or jobs the candidate applied to.
- INSERT: recruiters only, `recruiter_id` must be self. UPDATE / DELETE: owner only.

### resumes
| Column | Type | Notes |
|---|---|---|
| id | uuid PK | |
| candidate_id | uuid, nullable | set for a candidate's own CV |
| uploaded_by | uuid | default `auth.uid()` |
| job_id | uuid, nullable | set for a recruiter's bulk upload |
| file_path | text | storage path, see below |
| file_hash | text | sha256 of the file bytes |
| raw_text | text | **backend only** |
| parsed | jsonb | `CandidateProfile`, **backend only** |
| embedding | float8[] | 384 numbers, **backend only** |
| health | jsonb | readability + gaming checks (later block), **backend only** |
| created_at | timestamptz | |

- Check: `candidate_id` or `job_id` must be set.
- Check `resumes_file_in_own_folder`: the first folder of `file_path` must equal `uploaded_by`, so a row can never point at another user's file. (The pipeline should still verify the folder and recompute the hash from the downloaded bytes.)
- INSERT forces `uploaded_by` to be the signed-in user (RLS), and storage uploads are allowed only into the user's own folder.
- INSERT (only the columns `candidate_id, uploaded_by, job_id, file_path, file_hash`):
  - candidate: `candidate_id = self`, `job_id` null
  - recruiter: `candidate_id` null, `job_id` = one of their jobs
- No user UPDATE. DELETE: the uploader. Deleting a resume cascades to its matches.
- SELECT: own CV; own bulk uploads; CVs of candidates who applied to one of your jobs.

### applications
| Column | Type | Notes |
|---|---|---|
| id | uuid PK | |
| candidate_id | uuid | default `auth.uid()` |
| job_id | uuid | |
| created_at | timestamptz | |

- Unique `(candidate_id, job_id)`.
- INSERT: candidates, self, open jobs only. DELETE: the candidate (withdraw).
- SELECT: own applications, or applications to your jobs.

### matches
| Column | Type | Notes |
|---|---|---|
| id | uuid PK | |
| resume_id, job_id | uuid | unique together |
| score | numeric(5,2) | 0–100 |
| label | text | `Apply`, `Stretch`, `Skip` |
| breakdown | jsonb | per-component scores, multipliers, inputs hash |
| matched_skills | jsonb | `[{skill, matched_to, similarity, quote, section}]` |
| missing_skills | jsonb | `{"must_have": [...], "nice_to_have": [...]}` |
| verdict | text | recruiter text, 2–4 lines (top 5 per job only) |
| tip | text | candidate one-liner |
| status | text | `new`, `shortlisted`, `rejected` (default `new`) |
| revealed_at | timestamptz, nullable | blind mode: when the recruiter revealed this candidate's identity |
| updated_at | timestamptz | set by trigger |

- Written **only by the backend**, except recruiters may UPDATE `status` and `revealed_at`.
- Trigger `matches_guard_reveal`: `revealed_at` can be set only while `status` is `shortlisted`, and once set it can never change or go back to null (an audit trail). Backend upserts must never send `status` or `revealed_at`.
- Blind mode is a screening aid, not a security boundary: a recruiter can still read an applicant's `resumes.parsed` through the API. It hides identity on the pages, in verdicts and in exports, and records when identity was revealed.
- SELECT: a candidate sees matches for their own CV. A recruiter sees matches for their own jobs **only** where the candidate applied to that job or the resume is their own bulk upload for that job. (Candidates are scored against every open job, but a recruiter never sees a non-applicant.)

## Storage

- Bucket `resumes`, private, 5 MB limit, PDF and DOCX only.
- Path: `<uploader user id>/<uuid>.<ext>`.
- Signed-in users can upload, read and delete only inside their own folder.
- A recruiter views an applicant's file through a short-lived signed URL created with the service role in `db/admin.py`.

## Helper functions

In schema `private` (not reachable through the API): `has_role`, `owns_job`, `job_is_open`, `has_applied`, `owns_resume`, `recruiter_sees_candidate`, `recruiter_can_see_match`. They exist so policies do not loop into each other. Code never calls them.

## What was tested (rolled back afterwards)

Reveal rules (added for blind mode): reveal is refused while a match is `new`, works once shortlisted, can never be undone; a recruiter still cannot edit a score; a candidate cannot change a status. Earlier: profiles auto-created with the right roles; a candidate cannot create a job, change their role, write parsed data or edit a score; a recruiter sees only the applicant's resume and match, can shortlist, and cannot edit a score; a non-applicant stays invisible to the recruiter.
