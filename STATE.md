# STATE (resume file) - Smart Study AI
Workspace: ~/smartstudy (venv ~/venv). Parent: main agent. Target: PythonAnywhere (free, SQLite) + GitHub public repo under mrrdwan370-a11y.
## Phases
- [x] 1 skeleton  - [x] 2 models+migrations  - [x] 3 services (engine.py, ai/services.py, rag.py), API (apps/api/views.py), seed_demo (works)
- [ ] 4 views+templates+AR  - [ ] 5 seed+tests  - [ ] 6 docker/docs  - [ ] 7 GitHub push  - [ ] 8 PA deploy + LLM verify  - [ ] 9 screenshots/zip/vault logins
## Decisions
- Django server-rendered + vanilla JS + DRF API (no Next.js in deployed demo; documented honestly).
- BM25 RAG (no embeddings). Offline fallback labelled. No simulated payments.
