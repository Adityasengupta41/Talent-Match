# Sample data

All people, companies and hospitals here are **fictional**. Any resemblance to real people is accidental.

| Folder / file | What it is |
|---|---|
| `jds/` | 3 job descriptions from different fields: data science, B2B sales, nursing |
| `resumes/` | 18 resumes in different layouts: single-column PDF, two-column PDF with a sidebar, DOCX, DOCX with a skills table, DOCX with contact details only in the header |
| `adversarial/` | 3 CVs that test the health checks: a hidden instruction, a keyword-stuffed skills list, and two columns with contact details only in the header. Built by `make_adversarial.py` |
| `expected.md` | Adi's own top 3 per job, the answer key for `talentmatch rank` and `talentmatch evaluate` |
| `generator/` | The script that built the JDs and resumes, so they can be rebuilt or changed |
| `private/` | Personal CVs for local testing. Ignored by git, never committed |

Rebuild the sample files (from the project folder):

```
uv run --with reportlab --with python-docx python seed/generator/build.py seed
```
