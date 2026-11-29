#!/bin/bash
# PythonAnywhere free-tier demo setup (SQLite, synchronous tasks). Run in a Bash console after cloning.
set -e
U=$(whoami); cd ~/smartstudy-ai
PY=python3.12; command -v $PY >/dev/null || PY=python3.10
$PY -m venv ~/venv-ss
. ~/venv-ss/bin/activate
pip install -q -r requirements-demo.txt
if [ ! -f .env.pa ]; then
SK=$(python -c "import secrets;print(secrets.token_urlsafe(50))")
cat > .env.pa <<EOT
SECRET_KEY=$SK
DEPLOYMENT_MODE=demo-hosted
PUBLIC_BASE_URL=https://$U.pythonanywhere.com
ALLOWED_HOSTS=$U.pythonanywhere.com
CSRF_TRUSTED_ORIGINS=https://$U.pythonanywhere.com
SQLITE_PATH=/home/$U/smartstudy-ai/db.sqlite3
MEDIA_ROOT=/home/$U/smartstudy-ai/media
EOT
fi
set -a; . ./.env.pa; set +a
python manage.py migrate -v0
python manage.py createcachetable
python manage.py collectstatic --noinput -v0
python manage.py seed_demo --out /home/$U/.demo_logins.json
cat > deploy/wsgi_pa.py <<EOT
import os, sys
for line in open('/home/$U/smartstudy-ai/.env.pa'):
    if '=' in line and not line.startswith('#'):
        k, v = line.strip().split('=', 1); os.environ.setdefault(k, v)
sys.path.insert(0, '/home/$U/smartstudy-ai')
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
from django.core.wsgi import get_wsgi_application
application = get_wsgi_application()
EOT
echo SETUP_DONE
