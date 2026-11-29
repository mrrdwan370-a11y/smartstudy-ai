try:
    from .celery import app as celery_app  # noqa: F401
except Exception:  # celery is optional in the hosted demo
    celery_app = None
