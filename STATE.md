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

## Run 2 end (7:32 PM)
- GitHub repo pushed: https://github.com/mrrdwan370-a11y/smartstudy-ai (PAT scope public_repo, file /tmp/ghtok in tools+workspace boxes; may vanish)
- LIVE: https://smartstudyai.pythonanywhere.com (new PA account smartstudyai, vault "PythonAnywhere login (smartstudyai)"; email alias mrrdwan370+smartstudy@gmail.com). Python 3.12 venv ~/venv-ss, code ~/smartstudy-ai, WSGI copied from deploy/wsgi_pa.py, static map /static/ -> staticfiles.
- OpenRouter key "smartstudy-ai" created, in PA ~/smartstudy-ai/.env.pa. Live tutor verified (nvidia/nemotron-3-ultra-550b-a55b:free answered).
- Vault logins "Smart Study AI demo (student|teacher|parent|institution|admin)".
- Cloud browser lease L-65icbzdqk55qfbhaq3e2ze26nd7y3zpo (config-c) may still be open; student logged in on tab 2.
- TODO: 1440x900 screenshots (viewport was 1280x720 via set-viewport width/height; try execute-js/other), teacher/parent/admin shots, AR screenshot check, code zip, final report, report pythonanywhere/github site outcomes done.
