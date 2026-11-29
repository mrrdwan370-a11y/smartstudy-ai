"""Background jobs. With REDIS_URL + Celery they run in workers; otherwise `run()` executes them synchronously."""
from datetime import timedelta

from django.utils import timezone

try:
    from celery import shared_task
except Exception:  # celery optional
    def shared_task(fn=None, **kw):
        return fn if fn else (lambda f: f)


def run(task, *args):
    from django.conf import settings
    if settings.CELERY_BROKER_URL and hasattr(task, "delay"):
        try:
            return task.delay(*args)
        except Exception:
            pass
    return task(*args)


@shared_task
def process_document(doc_id):
    from apps.ai import rag
    from .models import UploadedDocument
    doc = UploadedDocument.objects.get(pk=doc_id)
    try:
        if doc.file:
            with doc.file.open("rb") as f:
                text = rag.extract_text(f, doc.kind)
        else:
            text = doc.text
        rag.ingest(doc, text)
    except Exception as e:  # corrupt or unsupported file
        doc.status, doc.error = "failed", f"Could not read file: {str(e)[:120]}"
        doc.save()


@shared_task
def send_revision_reminders():
    from apps.accounts.models import Notification
    from .models import Flashcard, RevisionSchedule
    n = 0
    for r in RevisionSchedule.objects.filter(done=False, notified=False, due_at__lte=timezone.now()).select_related("topic", "student"):
        Notification.objects.create(user=r.student, kind="revision", title=f"Time to revise {r.topic.name_en}", body=r.reason, url=f"/app/quiz/?topic={r.topic_id}")
        r.notified = True
        r.save(update_fields=["notified"])
        n += 1
    return n
