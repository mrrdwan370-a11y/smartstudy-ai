import os
from celery import Celery
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
app = Celery("smartstudy")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks(["apps.learning", "apps.ai"])
app.conf.beat_schedule = {"revision-reminders": {"task": "apps.learning.tasks.send_revision_reminders", "schedule": 3600.0}}
