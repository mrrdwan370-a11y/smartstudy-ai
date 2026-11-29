import re
from datetime import timedelta

from django.utils import timezone

from .models import Answer, LearningActivity, QuizAttempt


def _norm(s):
    s = (s or "").strip().lower().replace("٫", ".")
    s = s.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))
    return re.sub(r"[\s,]+", "", s).rstrip(".")


def grade(question, response):
    """Returns (is_correct, misconception_label)."""
    if question.kind in ("mcq", "tf"):
        ok = str(response).strip() == str(question.answer)
        mis = ""
        if not ok and str(response).strip().isdigit():
            mis = question.misconceptions.get(str(response).strip(), "") if question.misconceptions else ""
        return ok, mis
    r = _norm(response)
    if not r:
        return False, ""
    cands = {_norm(question.answer)} | {_norm(a) for a in question.accepted}
    if r in cands:
        return True, ""
    try:
        return any(abs(float(r) - float(c)) < 1e-6 for c in cands if re.match(r"^-?\d+(\.\d+)?$", c)), ""
    except ValueError:
        return False, ""


def finish_attempt(attempt, responses, total_seconds):
    """responses: {question_id: {"r": response, "s": seconds}}. Stores Answer rows, scores, logs an activity. Idempotent on finished attempts."""
    if attempt.finished_at:
        return attempt
    now = timezone.now()
    qs = list(attempt.assessment.questions.all())
    correct = 0
    for q in qs:
        resp = responses.get(str(q.id)) or responses.get(q.id) or {}
        ok, mis = grade(q, resp.get("r", ""))
        correct += ok
        Answer.objects.create(attempt=attempt, question=q, response=str(resp.get("r", ""))[:400], is_correct=ok,
                              seconds=min(int(resp.get("s", 0) or 0), 900), misconception=mis, created_at=now)
    attempt.finished_at = now
    attempt.score = correct / len(qs) if qs else 0
    attempt.total_seconds = min(int(total_seconds or 0), 4 * 3600)
    attempt.save()
    kind = attempt.assessment.kind
    first_topic = qs[0].topic if qs and len({q.topic_id for q in qs}) == 1 else None
    LearningActivity.objects.create(student=attempt.student, kind="diagnostic" if kind == "diagnostic" else "quiz", topic=first_topic,
                                    seconds=attempt.total_seconds, score=attempt.score, meta={"attempt": attempt.id})
    from . import engine
    engine.record_answers_and_update(attempt.student, attempt)
    return attempt
