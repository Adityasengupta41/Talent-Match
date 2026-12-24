"""Live check of every key in .env. Never prints key values.
Run from the project folder:  uv run --with python-dotenv --with httpx scripts/check_env.py
"""
import os

import httpx
from dotenv import load_dotenv

load_dotenv()
names = ["SUPABASE_URL", "SUPABASE_ANON_KEY", "SUPABASE_SERVICE_ROLE_KEY", "GROQ_API_KEY", "GROQ_MODEL"]
for n in names:
    v = os.getenv(n)
    print(f"{n:28} {'present' if v else 'MISSING'}")

url = os.getenv("SUPABASE_URL", "").rstrip("/")

r = httpx.get(f"{url}/auth/v1/settings", headers={"apikey": os.getenv("SUPABASE_ANON_KEY", "")}, timeout=20)
print("\nAnon key:", "works" if r.status_code == 200 else f"FAILED ({r.status_code})")
if r.status_code == 200:
    print("Confirm email off:", "yes" if r.json().get("mailer_autoconfirm") else "NO - turn it off in the dashboard")

sk = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "")
headers = {"apikey": sk}
if sk.startswith("eyJ"):  # legacy JWT service_role key also needs the Authorization header
    headers["Authorization"] = f"Bearer {sk}"
r = httpx.get(f"{url}/rest/v1/profiles?select=id&limit=1", headers=headers, timeout=20)
print("Secret key:", "works" if r.status_code == 200 else f"FAILED ({r.status_code})")

r = httpx.get("https://api.groq.com/openai/v1/models",
              headers={"Authorization": f"Bearer {os.getenv('GROQ_API_KEY', '')}"}, timeout=20)
if r.status_code == 200:
    ids = [m["id"] for m in r.json()["data"]]
    print("Groq key: works | model available:", "yes" if os.getenv("GROQ_MODEL") in ids else "NO - check GROQ_MODEL")
else:
    print(f"Groq key: FAILED ({r.status_code})")
