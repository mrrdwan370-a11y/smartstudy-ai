# Smart Study AI
*Learn Smarter. Understand Deeper. Achieve More.*

AI personalised-learning platform: diagnostic, adaptive mastery engine, AI tutor, quiz generator, study planner, document library with retrieval, spaced revision, and student / teacher / parent / institution / admin dashboards. Arabic (RTL) and English.

## Run it
```
python -m venv venv && . venv/bin/activate && pip install -r requirements.txt
cp .env.example .env
python manage.py migrate && python manage.py createcachetable
python manage.py seed_demo --out demo_logins.json    # random passwords go to this file, not the terminal
python manage.py runserver
```
Full stack: `docker compose up --build` (Postgres, Redis, Django, Celery worker, Celery beat).
Tests: `pytest`.

## Demo accounts
`seed_demo` creates `student@`, `teacher@`, `parent@`, `institution@`, `admin@smartstudy.demo` with random passwords written to the `--out` file.

## What is real and what is not
Real: auth with roles and parental consent, the mastery / forgetting / SM-2 / planner engine (calculated from stored answers), question bank with adaptive selection, grading, BM25 retrieval over uploaded PDF/TXT/MD, REST API, audit log, entitlements per plan, real LLM calls through any OpenAI-compatible endpoint (free OpenRouter models by default) with a clearly labelled offline fallback when no model is reachable.

Limits:
- Server-rendered Django + vanilla JS. No Next.js/React frontend.
- Retrieval is BM25, not embeddings. No OCR for scanned PDFs.
- Payments: Stripe checkout and signed webhook are implemented but untested against a live account. Without keys, upgrade requests are only recorded and an admin grants plans manually (audit-logged). Success is never simulated.
- Google sign-in and email delivery need credentials; inactive otherwise.
- Postgres, Redis and Celery only run under docker-compose. The hosted demo uses SQLite and synchronous tasks.
- Free LLM models can be rate-limited or slow.
- The landing page stories are labelled illustrative. Seeded progress data is simulated sample data.
- The privacy page is a summary, not legal advice.

Docs: `docs/`.
