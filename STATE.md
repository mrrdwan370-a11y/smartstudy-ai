# STATE (resume file) - Smart Study AI
Workspace: ~/smartstudy (venv ~/venv). Parent: main agent. Target: PythonAnywhere (free, SQLite) + GitHub public repo under mrrdwan370-a11y.
## Phases
- [x] 1 skeleton  - [x] 2 models+migrations  - [x] 3 services (engine.py, ai/services.py, rag.py), API (apps/api/views.py), seed_demo (works)
- [ ] 4 views+templates+AR  - [ ] 5 seed+tests  - [ ] 6 docker/docs  - [ ] 7 GitHub push  - [ ] 8 PA deploy + LLM verify  - [ ] 9 screenshots/zip/vault logins
## Decisions
- Django server-rendered + vanilla JS + DRF API (no Next.js in deployed demo; documented honestly).
- BM25 RAG (no embeddings). Offline fallback labelled. No simulated payments.
## Progress (run 1)
- Done: models, engine, ai services, API views/urls, web views.py + urls.py, CSS/JS (app.css, app.js), seed_demo (works, writes pw JSON via --out).
- TODO NEXT: templates in apps/web/templates/web/ (base, base_app, landing, auth/*, student/*, teacher/*, parent/*, admin/*, institution, report, attempt, profile, billing, support, notifications, privacy, consent), AR dict (apps/web/ar.py, extract t-tags with a script), tests, docker files, docs, push to GitHub (PAT via browser on config-h like OmniReply agent), deploy PA.

## Run 2
- Tests green (62). AR dict done. Docker/docs/README done. NEXT: commit, GitHub repo+push (config-h browser), PA deploy, LLM verify, screenshots, zip, vault logins, final report.
