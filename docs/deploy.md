# Deploying TalentMatch to Render

The app runs as one free web service, described in `render.yaml`. This guide holds names only.
Never write a key or password into this file, `render.yaml` or a chat.

## Before you start

- The branches are merged into `main`, and `app/Home.py` calls `setup_logging()`. Without that call
  the live logs are not masked.
- `main` is pushed to the private GitHub repository `talentmatch`, with `render.yaml` in its top
  folder.
- The **CI** run for that push is green, on the repository's **Actions** tab.
- Your local `.env` is open in an editor, to copy the values from.

## 1. Create the service

1. Log in at <https://dashboard.render.com>.
2. Click **New**, then **Blueprint**.
3. Find the `talentmatch` repository and click **Connect**. If it is not listed, give Render's
   GitHub app access to it first.
4. Enter a Blueprint name, such as `talentmatch`, and choose the branch `main`. Leave the Blueprint
   path as it is: `render.yaml` is in the top folder.
5. Render asks for the values that `render.yaml` leaves out. Copy each one from `.env`, without
   quotes or spaces around it:

   | Name | Where the value is |
   |---|---|
   | `SUPABASE_URL` | `.env` |
   | `SUPABASE_ANON_KEY` | `.env` |
   | `SUPABASE_SERVICE_ROLE_KEY` | `.env`, secret: it bypasses all access rules |
   | `GROQ_API_KEY` | `.env`, secret |

   Two more are set by `render.yaml`, so Render does not ask for them: `UV_PYTHON_INSTALL_DIR` and
   `GROQ_MODEL`. The demo passwords do not belong on Render: only `seed/load_demo.py` uses them,
   on your own computer.
6. Check the list of changes: one web service named `talentmatch`, on the free plan, in Singapore.
   Click **Deploy Blueprint**.

## 2. Set the model for tonight

`render.yaml` sets `GROQ_MODEL` to `openai/gpt-oss-120b`. Tonight the service should use the smaller
`openai/gpt-oss-20b`:

1. Open the `talentmatch` service and click **Environment** in the left pane.
2. Under **Environment Variables**, click **Edit** if it is shown.
3. Change the value of `GROQ_MODEL` to `openai/gpt-oss-20b`.
4. In the save menu choose **Save and deploy**. If the first build has not finished yet, choose
   **Save, rebuild, and deploy** instead.

To go back, set it to `openai/gpt-oss-120b` in the same way. Expect a later push that changes
`render.yaml` to put `openai/gpt-oss-120b` back: Render applies that file again and overwrites
settings that conflict with it. Check this value after such a push.

## 3. Wait for the build

1. Open the service's **Logs**. The build installs the packages, then runs `talentmatch warmup`,
   which must print `OK    Embeddings: 384 numbers`.
2. Wait until the service is shown as **Live**.
3. Copy its address from the top of the service's page. It looks like
   `https://talentmatch-xxxx.onrender.com`.

If the build fails, read the last lines of the log. If the service starts but the login page reports
a problem, check the four names from step 1 for a typing mistake or an extra space.

## 4. Tell Supabase the address

1. Open <https://supabase.com/dashboard/project/_/auth/url-configuration> and choose the
   `talentmatch` project. In the menu this is **Authentication**, then **URL Configuration**.
2. Set **Site URL** to the Render address, with `https://` and without a slash at the end.
3. Save.

Links in Supabase's emails, such as password resets, lead to this address.

**Leaked password protection** refuses passwords known from data leaks. Supabase offers it on the Pro
plan and above, so skip it on the free plan.

## 5. Smoke test

From the project folder, with the real address:

```
uv run talentmatch smoke https://talentmatch-xxxx.onrender.com
```

It waits up to 120 seconds for a sleeping server. Success looks like this:

```
OK    Health: the server answers
OK    Page: the HTML loads
```

This proves that the server runs and the page is served. It does not log in, so also open the address
in a browser and log in once: that is the first real check of the Supabase keys. `GROQ_API_KEY` is
only used once a resume or a job is processed.

## Good to know

- A free service goes to sleep after 15 minutes without visitors. The next visit takes about a minute.
- Render deploys again after each push to `main`.
- Render asks for the values in step 1 only once. Change them later on the service's **Environment**
  page.
