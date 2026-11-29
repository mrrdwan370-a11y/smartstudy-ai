# Deployment
**Full stack:** `docker compose up --build` with `.env` from `.env.example`.
**Free hosted demo (PythonAnywhere):** clone repo, create venv, `pip install -r requirements.txt` (skip celery/redis/psycopg2 if unavailable), set `.env.pa` (SECRET_KEY, DEPLOYMENT_MODE=demo-hosted, PUBLIC_BASE_URL, AI_API_KEY), run migrate, createcachetable, seed_demo, collectstatic, map /static/ and /media/, then press Reload on the Web tab.
