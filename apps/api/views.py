import hashlib
import hmac
import json
import time
from apps.web.dyn import dyn, ddate
from datetime import timedelta

import requests as http
from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db.models import Avg, Count, Q, Sum
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from rest_framework.decorators import api_view, parser_classes, permission_classes, throttle_classes
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle, UserRateThrottle

from apps.accounts.models import Notification, User, audit
from apps.ai import services as ai
from apps.ai.models import AIConversation, AIMessage, AIUsage
from apps.billing.entitlements import can_start_quiz, can_use_ai, plan_info
from apps.billing.models import PLANS, Payment, Subscription
from apps.learning import engine
from apps.learning.grading import finish_attempt
from apps.learning.models import (Assessment, AssessmentQuestion, Flashcard, Folder, Highlight, Lesson, LessonProgress, Question,
                                  QuizAttempt, StudyPlan, StudyTask, Subject, Topic, TopicMastery, UploadedDocument)
from apps.learning import tasks as jobs


class AIThrottle(UserRateThrottle):
    rate = "30/min"
    scope = "ai"


def student_only(request):
    if request.user.role != "student" and not request.user.is_platform_admin:
        raise PermissionDenied("Student account required")
    return request.user


def err(msg, status=400, **extra):
    return Response({"error": msg, **extra}, status=status)


def tr(obj, field, lang):
    v = getattr(obj, f"{field}_{lang}", "") if lang == "ar" else ""
    return v or getattr(obj, f"{field}_en")


@api_view(["GET"])
@permission_classes([AllowAny])
def api_index(request):
    return Response({"name": "Smart Study AI API", "version": "v1", "auth": "session cookie + CSRF token (X-CSRFToken)",
                     "endpoints": [{"path": "/api/v1/" + str(p.pattern), "view": p.callback.__name__, "doc": (p.callback.__doc__ or "").strip()}
                                   for p in __import__("apps.api.urls", fromlist=["urlpatterns"]).urlpatterns]})


@api_view(["GET"])
def me(request):
    u = request.user
    return Response({"id": u.id, "email": u.email, "name": u.full_name, "role": u.role, "language": u.language, "plan": plan_info(u)})


@api_view(["GET"])
def subjects(request):
    lang = request.lang
    out = []
    for s in Subject.objects.prefetch_related("topics"):
        out.append({"id": s.id, "name": s.name(lang), "icon": s.icon, "color": s.color,
                    "topics": [{"id": t.id, "name": t.name(lang)} for t in s.topics.all()]})
    return Response(out)


def mastery_rows(user, lang):
    rows = []
    for m in engine.student_mastery(user):
        rows.append({"topic_id": m.topic_id, "topic": m.topic.name(lang), "subject": m.topic.subject.name(lang), "score": round(m.score * 100), "confidence": round(m.confidence * 100),
                     "retention": round(m.retention * 100), "attempts": m.attempts, "avg_seconds": m.avg_seconds, "repeated_mistakes": m.repeated_mistakes,
                     "last_practiced": m.last_practiced.isoformat() if m.last_practiced else None})
    return sorted(rows, key=lambda r: r["score"])


@api_view(["GET"])
def mastery(request):
    """Per-topic mastery with confidence and predicted retention (transparent algorithm: docs/ADAPTIVE_ENGINE.md)."""
    return Response(mastery_rows(student_only(request), request.lang))


@api_view(["GET", "POST"])
def recommendations(request):
    u = student_only(request)
    recs = engine.build_recommendations(u) if request.method == "POST" else u.recommendations.filter(dismissed=False)[:6]
    return Response([{"id": r.id, "kind": r.kind, "title": dyn(r.title, request.lang), "reason": dyn(r.reason, request.lang), "url": r.url} for r in recs])


def dashboard_data(student, lang="en"):
    """Every metric below is a query over real rows."""
    now = timezone.now()
    kp = engine.refresh_profile(student)
    weak, strong, forgotten = engine.strong_weak(student)
    week = []
    for d in range(6, -1, -1):
        day = timezone.localdate() - timedelta(days=d)
        acts = student.activities.filter(created_at__date=day)
        week.append({"day": ddate(day, "%a", lang), "minutes": round((acts.aggregate(s=Sum("seconds"))["s"] or 0) / 60),
                     "score": round(100 * (acts.filter(score__isnull=False).aggregate(a=Avg("score"))["a"] or 0))})
    quiz = QuizAttempt.objects.filter(student=student, finished_at__isnull=False)
    today = timezone.localdate()
    plan = student.plans.filter(active=True).first()
    tasks = list(plan.tasks.filter(done=False, due_date__gte=today).order_by("due_date")[:6]) if plan else []
    todays = plan.tasks.filter(due_date=today) if plan else StudyTask.objects.none()
    goal = student.student_profile.daily_goal_minutes if hasattr(student, "student_profile") else 45
    mins_today = round((student.activities.filter(created_at__date=today).aggregate(s=Sum("seconds"))["s"] or 0) / 60)
    fc = engine.memory_retention_stats(student)
    return {
        "overall_score": kp.overall_score, "level": kp.level, "streak": kp.streak_days, "consistency": round(kp.consistency * 100),
        "study_hours": round((student.activities.aggregate(s=Sum("seconds"))["s"] or 0) / 3600, 1),
        "lessons_completed": LessonProgress.objects.filter(student=student).count(), "lessons_total": Lesson.objects.count(),
        "quiz_count": quiz.count(), "quiz_avg": round(100 * (quiz.aggregate(a=Avg("score"))["a"] or 0)),
        "recent_quizzes": [{"title": a.assessment.title, "score": round((a.score or 0) * 100), "date": ddate(a.finished_at, "%b %d", lang)} for a in quiz.select_related("assessment").order_by("-finished_at")[:5]],
        "weak": [{"id": m.topic_id, "topic": m.topic.name(lang), "score": round(m.score * 100)} for m in weak[:5]],
        "strong": [{"id": m.topic_id, "topic": m.topic.name(lang), "score": round(m.score * 100)} for m in strong[:5]],
        "forgotten": [{"id": m.topic_id, "topic": m.topic.name(lang), "retention": round(m.retention * 100)} for m in forgotten[:5]],
        "week": week, "goal_minutes": goal, "minutes_today": mins_today,
        "tasks_today": {"done": todays.filter(done=True).count(), "total": todays.count()},
        "upcoming": [{"id": t.id, "title": dyn(t.title, lang), "due": t.due_date.isoformat(), "minutes": t.minutes, "kind": t.kind} for t in tasks],
        "cards": fc,
    }


@api_view(["GET"])
def dashboard(request):
    return Response(dashboard_data(student_only(request), request.lang))


# ---- Tutor -------------------------------------------------------------------
@api_view(["GET", "POST"])
def conversations(request):
    u = request.user
    if request.method == "POST":
        c = AIConversation.objects.create(user=u, mode=request.data.get("mode", "intermediate"), language=request.data.get("language") or request.lang,
                                          subject_id=request.data.get("subject") or None)
        return Response({"id": c.id})
    return Response([{"id": c.id, "title": c.title, "mode": c.mode, "updated": c.updated_at.isoformat()} for c in u.ai_conversations.all()[:30]])


@api_view(["GET", "PATCH", "DELETE"])
def conversation_detail(request, pk):
    c = get_object_or_404(AIConversation, pk=pk, user=request.user)
    if request.method == "DELETE":
        c.delete()
        return Response({"ok": True})
    if request.method == "PATCH":
        if request.data.get("mode") in ai.MODES:
            c.mode = request.data["mode"]
        if request.data.get("language") in ("en", "ar"):
            c.language = request.data["language"]
        c.save()
    return Response({"id": c.id, "mode": c.mode, "language": c.language, "messages": [
        {"id": m.id, "role": m.role, "content": m.content, "sources": m.sources, "engine": m.engine} for m in c.messages.all()]})


@api_view(["POST"])
@throttle_classes([AIThrottle])
def send_message(request, pk):
    """Send a message to the AI tutor. intent: explain | hint | answer | followups. Counts against the plan's daily AI allowance."""
    c = get_object_or_404(AIConversation, pk=pk, user=request.user)
    u = request.user
    if u.consent_status == "pending":
        return err("Parental consent is required before the AI tutor can be used.", 403)
    ok, used, cap = can_use_ai(u)
    if not ok:
        return err(f"Daily AI limit reached ({used}/{cap}) on the {plan_info(u)['name']} plan.", 402, upgrade=True)
    text = str(request.data.get("text", "")).strip()[:2000]
    if not text:
        return err("Empty message")
    intent = request.data.get("intent", "explain")
    m = AIMessage.objects.create(conversation=c, role="user", content=text)
    if c.messages.count() <= 1:
        c.title = text[:60]
        c.save()
    reply = ai.tutor_reply(u, c, text, intent)
    if u.role == "student":
        u.activities.create(kind="tutor", seconds=120, meta={"conversation": c.id})
    return Response({"user": {"id": m.id, "content": m.content}, "assistant": {"id": reply.id, "content": reply.content, "sources": reply.sources, "engine": reply.engine},
                     "remaining": cap - used - 1})


# ---- Assessments ---------------------------------------------------------------
def serialize_question(q, lang):
    return {"id": q.id, "kind": q.kind, "text": q.text(lang), "options": q.options if q.kind == "mcq" else (["True", "False"] if q.kind == "tf" else []), "difficulty": q.difficulty,
            "topic": q.topic.name(lang)}


@api_view(["POST"])
@throttle_classes([AIThrottle])
def start_assessment(request):
    """Start a diagnostic, quiz or timed exam. Body: kind, topic_id|subject_id, n, source (bank|ai), kinds[], difficulty, assignment_id."""
    u = student_only(request)
    lang = request.lang
    ok, n_done, cap = can_start_quiz(u)
    if not ok:
        return err(f"Daily quiz limit reached ({n_done}/{cap}) on your plan.", 402, upgrade=True)
    d = request.data
    kind = d.get("kind", "quiz")
    notes, engine_name, assignment = [], "question-bank", None
    if d.get("assignment_id"):
        from apps.learning.models import Assignment
        assignment = get_object_or_404(Assignment, pk=d["assignment_id"], classroom__enrollments__student=u)
        a = assignment.assessment
        engine_name = "teacher"
    else:
        n = min(max(int(d.get("n") or 5), 1), 15 if kind != "diagnostic" else 18)
        if kind == "diagnostic":
            topics = list(Topic.objects.all())
            qs = []
            for t in topics:  # 2 questions per topic at mixed difficulty: no single quiz decides the level
                qs += engine.pick_questions(u, [t], 2)
            a = Assessment.objects.create(owner=u, kind="diagnostic", title="Diagnostic assessment", source="bank")
        else:
            topic = Topic.objects.filter(pk=d.get("topic_id")).first()
            subject = Subject.objects.filter(pk=d.get("subject_id")).first() or (topic.subject if topic else None)
            if not topic and not subject:
                return err("Choose a topic or a subject")
            topics = [topic] if topic else list(subject.topics.all())
            kinds = tuple(d.get("kinds") or ["mcq", "tf", "short"])
            if d.get("source") == "ai" and topic:
                allowed, used, capai = can_use_ai(u)
                if not allowed:
                    return err(f"Daily AI limit reached ({used}/{capai}).", 402, upgrade=True)
                qs, engine_name, notes = ai.generate_questions(u, topic, n, kinds, d.get("difficulty"), lang)
            else:
                qs = [q for q in engine.pick_questions(u, topics, n * 2) if q.kind in kinds][:n]
            title = f"{'Exam' if kind == 'exam' else 'Quiz'}: {(topic or subject).name(lang)}" if topic else f"{'Exam' if kind == 'exam' else 'Quiz'}: {subject.name(lang)}"
            a = Assessment.objects.create(owner=u, kind=kind, title=title, subject=(topic.subject if topic else subject), source="ai" if engine_name not in ("question-bank", "offline") else "bank",
                                          engine=engine_name, time_limit_min=(int(d.get("minutes") or max(len(qs), 1) * 1.5) if kind == "exam" else None))
        for i, q in enumerate(qs):
            AssessmentQuestion.objects.create(assessment=a, question=q, position=i)
    if not a.questions.exists():
        return err("No questions available for that selection yet")
    att = QuizAttempt.objects.create(student=u, assessment=a, assignment=assignment)
    qs = list(a.questions.select_related("topic").order_by("assessmentquestion__position"))
    return Response({"attempt_id": att.id, "title": a.title, "kind": a.kind, "time_limit_min": a.time_limit_min, "engine": engine_name, "notes": notes,
                     "questions": [serialize_question(q, lang) for q in qs]})


@api_view(["POST"])
def submit_attempt(request, pk):
    """Submit answers {answers: {question_id: {r, s}}, total_seconds}. Returns graded results, explanations and updated mastery."""
    u = student_only(request)
    att = get_object_or_404(QuizAttempt, pk=pk, student=u)
    if att.finished_at:
        return err("Already submitted", 409)
    if att.assessment.time_limit_min and (timezone.now() - att.started_at).total_seconds() > att.assessment.time_limit_min * 60 + 30:
        pass  # late submissions are still graded but flagged below
    late = bool(att.assessment.time_limit_min and (timezone.now() - att.started_at).total_seconds() > att.assessment.time_limit_min * 60 + 30)
    finish_attempt(att, request.data.get("answers") or {}, request.data.get("total_seconds") or int((timezone.now() - att.started_at).total_seconds()))
    if att.assessment.kind == "diagnostic" and hasattr(u, "student_profile"):
        u.student_profile.diagnostic_done = True
        u.student_profile.save()
    return Response(attempt_payload(att, request.lang, late))


def attempt_payload(att, lang, late=False):
    ans = list(att.answers.select_related("question__topic").order_by("id"))
    items = []
    for a in ans:
        q = a.question
        correct_text = q.options[int(q.answer)] if q.kind in ("mcq", "tf") and q.options else q.answer
        if q.kind == "tf":
            correct_text = ["True", "False"][int(q.answer)]
        items.append({"question": q.text(lang), "topic": q.topic.name(lang), "your": a.response if q.kind not in ("mcq",) else (q.options[int(a.response)] if a.response.isdigit() and int(a.response) < len(q.options) else a.response),
                      "correct": correct_text, "is_correct": a.is_correct, "seconds": a.seconds, "explanation": q.explanation(lang), "misconception": a.misconception, "difficulty": q.difficulty})
    by_topic = {}
    for a in ans:
        t = a.question.topic
        d = by_topic.setdefault(t.id, {"topic": t.name(lang), "right": 0, "total": 0})
        d["total"] += 1
        d["right"] += a.is_correct
    mis = sorted({a.misconception for a in ans if a.misconception})
    times = [a.seconds for a in ans if a.seconds]
    return {"attempt_id": att.id, "score": round((att.score or 0) * 100), "title": att.assessment.title, "late": late, "seconds": att.total_seconds,
            "avg_seconds": round(sum(times) / len(times), 1) if times else 0, "items": items, "by_topic": list(by_topic.values()), "misconceptions": mis,
            "mastery": mastery_rows(att.student, lang)[:6], "next": [{"title": dyn(r.title, lang), "reason": dyn(r.reason, lang), "url": r.url} for r in att.student.recommendations.filter(dismissed=False)[:3]]}


@api_view(["GET"])
def attempt_detail(request, pk):
    from apps.accounts.permissions import can_view_student
    att = get_object_or_404(QuizAttempt, pk=pk)
    if not can_view_student(request.user, att.student):
        raise PermissionDenied
    return Response(attempt_payload(att, request.lang))


# ---- Planner -------------------------------------------------------------------
def plan_json(p, lang="en"):
    return {"id": p.id, "title": dyn(p.title, lang), "start": p.start_date.isoformat(), "end": p.end_date.isoformat(), "daily_minutes": p.daily_minutes, "active": p.active,
            "exam_date": p.exam_date.isoformat() if p.exam_date else None,
            "tasks": [{"id": t.id, "title": dyn(t.title, lang) if t.auto else t.title, "kind": t.kind, "due": t.due_date.isoformat(), "minutes": t.minutes, "done": t.done, "auto": t.auto, "reason": dyn(t.reason, lang)}
                      for t in p.tasks.all()]}


@api_view(["GET", "POST"])
def plans(request):
    """GET: your plans. POST: generate a plan {daily_minutes, days, exam_date, priorities:{subject_id: 1..5}}."""
    u = student_only(request)
    if request.method == "POST":
        info = plan_info(u)
        if u.plans.count() >= info["plans"]:
            return err(f"Your {info['name']} plan allows {info['plans']} study plan(s). Delete one or upgrade.", 402, upgrade=True)
        d = request.data
        try:
            exam = timezone.datetime.strptime(d["exam_date"], "%Y-%m-%d").date() if d.get("exam_date") else None
            p = engine.generate_plan(u, min(max(int(d.get("daily_minutes") or 45), 15), 360), min(max(int(d.get("days") or 7), 1), 30), exam, d.get("priorities") or {}, d.get("title") or None)
        except (ValueError, TypeError):
            return err("Invalid plan settings")
        u.plans.exclude(pk=p.pk).update(active=False)
        return Response(plan_json(p, request.lang))
    return Response([plan_json(p, request.lang) for p in u.plans.all()[:5]])


@api_view(["POST"])
def plan_adjust(request, pk):
    """Re-plan the remaining auto-generated tasks from the latest mastery. Manual and completed tasks are kept."""
    u = student_only(request)
    p = get_object_or_404(StudyPlan, pk=pk, student=u)
    engine.adjust_plan(u, p)
    return Response(plan_json(p, request.lang))


@api_view(["POST"])
def task_create(request, pk):
    u = student_only(request)
    p = get_object_or_404(StudyPlan, pk=pk, student=u)
    try:
        t = StudyTask.objects.create(plan=p, title=str(request.data["title"])[:200], kind=request.data.get("kind", "custom") if request.data.get("kind") in dict(StudyTask.KINDS) else "custom",
                                     due_date=timezone.datetime.strptime(request.data["due"], "%Y-%m-%d").date(), minutes=min(int(request.data.get("minutes") or 20), 300))
    except (KeyError, ValueError):
        return err("title and a valid due date are required")
    return Response({"id": t.id})


@api_view(["PATCH", "DELETE"])
def task_detail(request, pk):
    u = student_only(request)
    t = get_object_or_404(StudyTask, pk=pk, plan__student=u)
    if request.method == "DELETE":
        t.delete()
        return Response({"ok": True})
    d = request.data
    if "done" in d:
        was = t.done
        t.done = bool(d["done"])
        if t.done and not was:
            u.activities.create(kind="plan", topic=t.topic, seconds=t.minutes * 60 // 2, meta={"task": t.id})
    if d.get("title"):
        t.title = str(d["title"])[:200]
    if d.get("minutes"):
        t.minutes = min(int(d["minutes"]), 300)
    if d.get("due"):
        t.due_date = timezone.datetime.strptime(d["due"], "%Y-%m-%d").date()
    t.save()
    return Response({"ok": True})


# ---- Flashcards / revision ---------------------------------------------------------
@api_view(["GET", "POST"])
def flashcards(request):
    u = student_only(request)
    if request.method == "POST":
        f, b = str(request.data.get("front", "")).strip()[:400], str(request.data.get("back", "")).strip()
        if not f or not b:
            return err("front and back are required")
        c = Flashcard.objects.create(student=u, front=f, back=b, topic_id=request.data.get("topic_id") or None)
        return Response({"id": c.id})
    due = u.flashcards.filter(due_at__lte=timezone.now()).order_by("due_at")[:30]
    return Response({"stats": engine.memory_retention_stats(u), "due": [{"id": c.id, "front": c.front, "back": c.back, "reps": c.repetitions, "interval": c.interval_days} for c in due],
                     "revisions": [{"topic": r.topic.name(request.lang), "reason": dyn(r.reason, request.lang)} for r in u.revisions.filter(done=False).select_related("topic")[:8]]})


@api_view(["POST"])
def flashcard_review(request, pk):
    """SM-2 review. quality: 0 (blackout) .. 5 (perfect). Below 3 counts as a lapse."""
    u = student_only(request)
    c = get_object_or_404(Flashcard, pk=pk, student=u)
    try:
        q = int(request.data.get("quality"))
        assert 0 <= q <= 5
    except (TypeError, ValueError, AssertionError):
        return err("quality 0-5 required")
    engine.review_card(c, q)
    u.activities.create(kind="flashcards", topic=c.topic, seconds=20, score=1.0 if q >= 3 else 0.0)
    return Response({"next_due": c.due_at.isoformat(), "interval_days": c.interval_days})


# ---- Library -------------------------------------------------------------------
def doc_json(d):
    return {"id": d.id, "title": d.title, "kind": d.kind, "status": d.status, "error": d.error, "chunks": d.chunk_count, "folder": d.folder_id, "subject": d.subject_id,
            "summary": d.summary, "summary_engine": d.summary_engine, "created": d.created_at.strftime("%b %d, %Y"), "flagged": d.flagged}


@api_view(["GET", "POST"])
@parser_classes([MultiPartParser, FormParser, JSONParser])
def documents(request):
    """GET: list/search your documents (?q=, ?folder=). POST: upload a PDF/TXT/MD file or create a typed note."""
    u = request.user
    if request.method == "POST":
        info = plan_info(u)
        if u.documents.count() >= info["docs"]:
            return err(f"Document limit reached for the {info['name']} plan ({info['docs']}).", 402, upgrade=True)
        f = request.FILES.get("file")
        title = (request.data.get("title") or (f.name if f else "") or "Untitled").strip()[:160]
        folder = Folder.objects.filter(pk=request.data.get("folder") or None, owner=u).first()
        subject = Subject.objects.filter(pk=request.data.get("subject") or None).first()
        if f:
            ext = f.name.rsplit(".", 1)[-1].lower() if "." in f.name else ""
            if ext not in settings.ALLOWED_UPLOAD_EXT:
                return err("Only PDF, TXT and MD files are allowed")
            if f.size > settings.MAX_UPLOAD_BYTES:
                return err(f"File too large (max {settings.MAX_UPLOAD_BYTES // 1048576} MB)")
            head = f.read(5)
            f.seek(0)
            if ext == "pdf" and head != b"%PDF-":
                return err("That file is not a valid PDF")
            doc = UploadedDocument.objects.create(owner=u, title=title, kind="pdf" if ext == "pdf" else "txt", file=f, status="processing", folder=folder, subject=subject)
        else:
            text = str(request.data.get("text", "")).strip()[:200000]
            if not text:
                return err("Provide a file or note text")
            doc = UploadedDocument.objects.create(owner=u, title=title, kind="note", text=text, status="processing", folder=folder, subject=subject)
        jobs.run(jobs.process_document, doc.id)
        doc.refresh_from_db()
        if u.role == "student":
            u.activities.create(kind="reading", seconds=60, meta={"doc": doc.id})
        return Response(doc_json(doc), status=201)
    qs = u.documents.filter(hidden=False)
    if request.GET.get("folder"):
        qs = qs.filter(folder_id=request.GET["folder"])
    q = request.GET.get("q", "").strip()
    if q:
        from apps.ai import rag
        hits = rag.retrieve(u, q, request.lang, k=8)
        ids = {h["id"] for h in hits if h["kind"] == "doc"}
        qs = qs.filter(Q(title__icontains=q) | Q(id__in=ids))
    return Response([doc_json(d) for d in qs[:100]])


@api_view(["GET", "DELETE"])
def document_detail(request, pk):
    d = get_object_or_404(UploadedDocument, pk=pk, owner=request.user)
    if request.method == "DELETE":
        if d.file:
            d.file.delete(save=False)
        d.delete()
        return Response({"ok": True})
    return Response({**doc_json(d), "text": d.text[:20000], "highlights": [{"id": h.id, "text": h.text, "note": h.note} for h in d.highlights.all()]})


@api_view(["POST"])
@throttle_classes([AIThrottle])
def document_summarize(request, pk):
    d = get_object_or_404(UploadedDocument, pk=pk, owner=request.user, status="ready")
    ok, used, cap = can_use_ai(request.user)
    if not ok:
        return err(f"Daily AI limit reached ({used}/{cap}).", 402, upgrade=True)
    ai.summarize_document(request.user, d, request.lang)
    return Response(doc_json(d))


@api_view(["POST"])
@throttle_classes([AIThrottle])
def document_flashcards(request, pk):
    u = student_only(request)
    d = get_object_or_404(UploadedDocument, pk=pk, owner=u, status="ready")
    ok, used, cap = can_use_ai(u)
    if not ok:
        return err(f"Daily AI limit reached ({used}/{cap}).", 402, upgrade=True)
    cards, eng = ai.make_flashcards(u, d, 8, request.lang)
    return Response({"created": len(cards), "engine": eng, "cards": [{"front": c.front, "back": c.back} for c in cards]})


@api_view(["POST"])
@throttle_classes([AIThrottle])
def document_ask(request, pk):
    d = get_object_or_404(UploadedDocument, pk=pk, owner=request.user, status="ready")
    ok, used, cap = can_use_ai(request.user)
    if not ok:
        return err(f"Daily AI limit reached ({used}/{cap}).", 402, upgrade=True)
    qn = str(request.data.get("question", "")).strip()[:500]
    if not qn:
        return err("question required")
    return Response(ai.ask_document(request.user, d, qn, request.lang))


@api_view(["POST", "DELETE"])
def document_highlights(request, pk):
    d = get_object_or_404(UploadedDocument, pk=pk, owner=request.user)
    if request.method == "DELETE":
        d.highlights.filter(pk=request.data.get("id")).delete()
        return Response({"ok": True})
    text = str(request.data.get("text", "")).strip()[:500]
    if not text:
        return err("text required")
    h = Highlight.objects.create(document=d, user=request.user, text=text, note=str(request.data.get("note", ""))[:300])
    return Response({"id": h.id})


@api_view(["GET", "POST"])
def folders(request):
    if request.method == "POST":
        n = str(request.data.get("name", "")).strip()[:80]
        if not n:
            return err("name required")
        f = Folder.objects.create(owner=request.user, name=n, parent_id=request.data.get("parent") or None)
        return Response({"id": f.id})
    return Response([{"id": f.id, "name": f.name, "parent": f.parent_id, "count": f.documents.count()} for f in request.user.folders.all()])


@api_view(["GET", "POST"])
def notifications(request):
    if request.method == "POST":
        request.user.notifications.filter(read=False).update(read=True)
        return Response({"ok": True})
    return Response([{"id": n.id, "title": n.title, "body": n.body, "url": n.url, "read": n.read, "when": n.created_at.strftime("%b %d %H:%M")} for n in request.user.notifications.all()[:30]])


@api_view(["GET"])
def usage(request):
    u = request.user
    ok, used, cap = can_use_ai(u)
    qok, qn, qcap = can_start_quiz(u)
    return Response({"plan": plan_info(u), "ai": {"used": used, "cap": cap}, "quizzes": {"used": qn, "cap": qcap}})


# ---- Billing -------------------------------------------------------------------
@api_view(["POST"])
def checkout(request):
    """Start a plan change. With a configured provider (Stripe) this returns a hosted checkout URL.
    Without one, a *request* is recorded for an admin: nothing is ever marked paid here."""
    u = request.user
    plan = request.data.get("plan")
    if plan not in ("pro", "institution"):
        return err("Unknown plan")
    sub, _ = Subscription.objects.get_or_create(user=u)
    amount = PLANS[plan]["price"] * 100
    if settings.PAYMENT_PROVIDER == "stripe" and settings.STRIPE_SECRET_KEY:
        price = settings.STRIPE_PRICE_PRO if plan == "pro" else settings.STRIPE_PRICE_INSTITUTION
        if not price:
            return err("Stripe price id is not configured for this plan", 503)
        r = http.post("https://api.stripe.com/v1/checkout/sessions", auth=(settings.STRIPE_SECRET_KEY, ""), timeout=20, data={
            "mode": "subscription", "line_items[0][price]": price, "line_items[0][quantity]": 1, "client_reference_id": str(u.id), "customer_email": u.email,
            "metadata[plan]": plan, "success_url": settings.PUBLIC_BASE_URL + "/app/billing/?ok=1", "cancel_url": settings.PUBLIC_BASE_URL + "/app/billing/"})
        if not r.ok:
            return err("Payment provider error", 502)
        j = r.json()
        Payment.objects.create(subscription=sub, plan=plan, amount_cents=amount, status="pending", provider="stripe", provider_ref=j["id"])
        return Response({"url": j["url"]})
    Payment.objects.create(subscription=sub, plan=plan, amount_cents=amount, status="requested")
    audit(u, "plan_requested", plan, request)
    return Response({"requested": True, "message": "Online payment is not configured on this deployment. Your upgrade request was recorded for an administrator."})


@csrf_exempt
@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([])
def stripe_webhook(request):
    """Verifies the Stripe-Signature HMAC; only a verified checkout.session.completed activates a plan."""
    secret = settings.STRIPE_WEBHOOK_SECRET
    if not secret:
        return err("webhook not configured", 503)
    payload = request.body
    sig = request.META.get("HTTP_STRIPE_SIGNATURE", "")
    try:
        parts = dict(p.split("=", 1) for p in sig.split(","))
        ts, v1 = parts["t"], parts["v1"]
        expected = hmac.new(secret.encode(), f"{ts}.".encode() + payload, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, v1) or abs(time.time() - int(ts)) > 600:
            return err("bad signature", 400)
    except Exception:
        return err("bad signature", 400)
    ev = json.loads(payload)
    if ev.get("type") == "checkout.session.completed":
        s = ev["data"]["object"]
        pay = Payment.objects.filter(provider="stripe", provider_ref=s["id"]).select_related("subscription").first()
        if pay and s.get("payment_status") in ("paid", "no_payment_required"):
            pay.status = "paid"
            pay.save()
            sub = pay.subscription
            sub.plan, sub.status, sub.provider, sub.provider_ref = pay.plan, "active", "stripe", s.get("subscription", "") or ""
            sub.save()
            audit(None, "plan_activated", f"{sub.user_id}:{pay.plan}")
    return Response({"ok": True})
