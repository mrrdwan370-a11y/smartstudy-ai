import json
import secrets
from apps.web.dyn import ddate
from datetime import timedelta
from urllib.parse import urlencode

import requests as http
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.core.exceptions import PermissionDenied
from django.core.mail import send_mail
from django.db.models import Avg, Count, Q, Sum
from django.http import Http404, HttpResponseRedirect
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.accounts.models import (Classroom, Enrollment, EmailToken, Institution, Notification, ParentLink, ParentProfile, StudentProfile, SupportTicket,
                                  TeacherProfile, User, AuditLog, audit)
from apps.accounts.permissions import can_view_student, role_required
from apps.ai.models import AIUsage
from apps.api.views import dashboard_data, mastery_rows
from apps.billing.entitlements import can_start_quiz, can_use_ai, plan_info
from apps.billing.models import PLANS, Payment, Subscription
from apps.learning import engine
from apps.learning.models import (Assessment, AssessmentQuestion, Assignment, Flashcard, Lesson, LessonProgress, Question, QuizAttempt, Subject,
                                  Topic, TopicMastery, UploadedDocument, LearningMaterial)

ST = ("student",)


def _t(request, text):
    from .ar import AR
    return AR.get(text, text) if request.lang == "ar" else text


def set_lang(request, code):
    code = code if code in ("en", "ar") else "en"
    request.session["lang"] = code
    if request.user.is_authenticated:
        request.user.language = code
        request.user.save(update_fields=["language"])
    r = redirect(request.GET.get("next") if (request.GET.get("next") or "").startswith("/") else "/")
    r.set_cookie("lang", code, max_age=31536000, samesite="Lax")
    return r


def set_theme(request, mode):
    mode = mode if mode in ("light", "dark") else "light"
    if request.user.is_authenticated:
        request.user.theme = mode
        request.user.save(update_fields=["theme"])
    r = redirect(request.GET.get("next") if (request.GET.get("next") or "").startswith("/") else "/")
    r.set_cookie("theme", mode, max_age=31536000, samesite="Lax")
    return r


FEATURES = [
    ("🤖", "AI personal tutor", "Step-by-step explanations in six modes, hints before answers, sources cited from your own notes."),
    ("🧭", "Diagnostic assessment", "Questions by topic measure accuracy, speed and misconceptions to find real knowledge gaps."),
    ("📊", "Adaptive learning engine", "A transparent mastery model per topic that drives difficulty, recommendations and revision."),
    ("🗓️", "Personalised study planner", "Daily and weekly plans built from weak topics, priorities and exam dates. Edit anything."),
    ("📝", "AI quiz generator", "Multiple choice, true/false, short answer and problem solving, timed exams and instant feedback."),
    ("🗂️", "Smart learning library", "Upload PDFs and notes, search, highlight, summarise, make flashcards and ask questions."),
    ("🔁", "Spaced revision", "SM-2 flashcards and forgetting-curve alerts bring back topics before you forget them."),
    ("👩‍🏫", "Teacher dashboard", "Classes, assignments, generated exams, struggling-student alerts and feedback."),
    ("👨‍👩‍👧", "Parent dashboard", "Progress, consistency and support areas with strict privacy controls."),
    ("🏫", "Institution tools", "Multiple classrooms, teachers, reports and subscription management."),
    ("🌍", "Arabic and English", "Full right-to-left support, dark mode and mobile-first design."),
    ("🔒", "Privacy first", "Role-based access, parental consent for under 13s, audit logs and upload restrictions."),
]


def landing(request):
    return render(request, "web/landing.html", {"plans": PLANS, "features": FEATURES, "mock": []})


def privacy(request):
    return render(request, "web/privacy.html")


@require_POST
def contact(request):
    email, body = request.POST.get("email", "").strip(), request.POST.get("message", "").strip()
    if not email or not body or "@" not in email:
        messages.error(request, _t(request, "Please enter a valid email and a message."))
    else:
        SupportTicket.objects.create(user=request.user if request.user.is_authenticated else None, email=email[:254], subject=(request.POST.get("subject") or "Contact form")[:160], body=body[:4000])
        messages.success(request, _t(request, "Thanks! Your message was received."))
    return redirect("/#contact")


# ---- auth ------------------------------------------------------------------
def _send_link(user, purpose, to_email, path_prefix, subject, request):
    tok = EmailToken.objects.create(user=user, purpose=purpose)
    link = f"{settings.PUBLIC_BASE_URL.rstrip('/')}{path_prefix}{tok.token}/"
    try:
        send_mail(subject, f"{subject}\n\n{link}\n\nIf you did not request this, ignore this email.", settings.DEFAULT_FROM_EMAIL, [to_email], fail_silently=True)
    except Exception:
        pass
    # In the hosted demo no mail server exists: show the link so the flow can be tried. Never done when email is configured.
    if not settings.EMAIL_CONFIGURED and settings.DEPLOYMENT_MODE == "demo-hosted":
        request.session["demo_link"] = {"purpose": purpose, "url": link}
    return link


def _throttled(key, limit=8, window=900):
    n = cache.get(key, 0)
    return n >= limit


def login_view(request):
    if request.user.is_authenticated:
        return redirect("app_home")
    if request.method == "POST":
        email = request.POST.get("email", "").strip().lower()
        ip = request.META.get("HTTP_X_FORWARDED_FOR", request.META.get("REMOTE_ADDR", "")).split(",")[0].strip()
        key = f"login:{email}:{ip}"
        if _throttled(key):
            messages.error(request, _t(request, "Too many failed attempts. Try again in 15 minutes."))
        else:
            user = authenticate(request, username=email, password=request.POST.get("password", ""))
            if user and user.is_active:
                cache.delete(key)
                login(request, user)
                request.session["lang"] = user.language
                audit(user, "login", request=request)
                nxt = request.POST.get("next") or request.GET.get("next") or ""
                return redirect(nxt if nxt.startswith("/") and not nxt.startswith("//") else "app_home")
            cache.set(key, cache.get(key, 0) + 1, 900)
            audit(None, "login_failed", email, request)
            messages.error(request, _t(request, "Wrong email or password."))
    return render(request, "web/auth/login.html", {"next": request.GET.get("next", "")})


def logout_view(request):
    if request.method == "POST":
        logout(request)
    return redirect("/")


def register(request):
    if request.user.is_authenticated:
        return redirect("app_home")
    ctx = {"form": request.POST}
    if request.method == "POST":
        p = request.POST
        email, name, role = p.get("email", "").strip().lower(), p.get("full_name", "").strip(), p.get("role", "student")
        pw = p.get("password", "")
        errs = []
        if role not in ("student", "teacher", "parent", "institution"):
            role = "student"
        if not name or "@" not in email:
            errs.append(_t(request, "Name and a valid email are required."))
        if User.objects.filter(email=email).exists():
            errs.append(_t(request, "An account with this email already exists."))
        if len(pw) < 8 or pw.lower() in ("password", "12345678", "123456789"):
            errs.append(_t(request, "Password must be at least 8 characters and not a common one."))
        birth = None
        if role == "student":
            try:
                birth = timezone.datetime.strptime(p.get("birth_date", ""), "%Y-%m-%d").date()
                if birth > timezone.localdate() or birth.year < 1920:
                    raise ValueError
            except ValueError:
                errs.append(_t(request, "Please enter your date of birth."))
        parent_email = p.get("parent_email", "").strip().lower()
        if birth and (timezone.localdate().year - birth.year - ((timezone.localdate().month, timezone.localdate().day) < (birth.month, birth.day))) < 13 and "@" not in parent_email:
            errs.append(_t(request, "Students under 13 need a parent or guardian email for consent."))
        if p.get("accept") != "on":
            errs.append(_t(request, "You must accept the terms and privacy policy."))
        if errs:
            for e in errs:
                messages.error(request, e)
            return render(request, "web/auth/register.html", ctx)
        user = User.objects.create_user(email, pw, full_name=name[:120], role=role, language=request.lang, birth_date=birth, parent_email=parent_email)
        Subscription.objects.get_or_create(user=user)
        if role == "student":
            StudentProfile.objects.create(user=user, grade_level=p.get("grade", "")[:40])
            if user.age is not None and user.age < 13:
                user.consent_status = "pending"
                user.save()
                _send_link(user, "consent", parent_email, "/consent/", "Smart Study AI: parental consent request", request)
        elif role == "teacher":
            TeacherProfile.objects.create(user=user)
        elif role == "parent":
            ParentProfile.objects.create(user=user)
        elif role == "institution":
            Institution.objects.create(name=p.get("org_name", "").strip()[:160] or f"{name}'s school", owner=user)
        _send_link(user, "verify", email, "/verify/", "Verify your Smart Study AI email", request)
        audit(user, "register", role, request)
        login(request, user)
        return redirect("app_home")
    return render(request, "web/auth/register.html", ctx)


def verify_email(request, token):
    t = get_object_or_404(EmailToken, token=token, purpose="verify", used=False)
    if timezone.now() - t.created_at > timedelta(days=3):
        raise Http404
    t.user.email_verified = True
    t.user.save(update_fields=["email_verified"])
    t.used = True
    t.save()
    messages.success(request, _t(request, "Email verified. Thank you!"))
    return redirect("app_home" if request.user.is_authenticated else "login")


@login_required
@require_POST
def resend_verification(request):
    _send_link(request.user, "verify", request.user.email, "/verify/", "Verify your Smart Study AI email", request)
    messages.info(request, _t(request, "Verification email sent." if settings.EMAIL_CONFIGURED else "Email delivery is not configured on this deployment."))
    return redirect(request.META.get("HTTP_REFERER") or "app_home")


def grant_consent(request, token):
    t = get_object_or_404(EmailToken, token=token, purpose="consent", used=False)
    if request.method == "POST":
        t.user.consent_status = "granted"
        t.user.save(update_fields=["consent_status"])
        t.used = True
        t.save()
        audit(None, "parental_consent_granted", t.user.email, request)
        return render(request, "web/consent.html", {"done": True})
    return render(request, "web/consent.html", {"child": t.user})


def google_start(request):
    if not settings.GOOGLE_CLIENT_ID:
        messages.error(request, _t(request, "Google sign-in is not configured on this deployment."))
        return redirect("login")
    state = secrets.token_urlsafe(16)
    request.session["g_state"] = state
    q = urlencode({"client_id": settings.GOOGLE_CLIENT_ID, "redirect_uri": settings.PUBLIC_BASE_URL.rstrip("/") + "/auth/google/callback/", "response_type": "code",
                   "scope": "openid email profile", "state": state})
    return redirect("https://accounts.google.com/o/oauth2/v2/auth?" + q)


def google_callback(request):
    if not settings.GOOGLE_CLIENT_ID or request.GET.get("state") != request.session.pop("g_state", None):
        raise PermissionDenied
    try:
        tok = http.post("https://oauth2.googleapis.com/token", timeout=15, data={
            "code": request.GET.get("code"), "client_id": settings.GOOGLE_CLIENT_ID, "client_secret": settings.GOOGLE_CLIENT_SECRET,
            "redirect_uri": settings.PUBLIC_BASE_URL.rstrip("/") + "/auth/google/callback/", "grant_type": "authorization_code"}).json()
        info = http.get("https://openidconnect.googleapis.com/v1/userinfo", headers={"Authorization": f"Bearer {tok['access_token']}"}, timeout=15).json()
        email = info["email"].lower()
        assert info.get("email_verified")
    except Exception:
        messages.error(request, _t(request, "Google sign-in failed."))
        return redirect("login")
    user = User.objects.filter(Q(google_sub=info["sub"]) | Q(email=email)).first()
    if not user:
        user = User.objects.create_user(email, None, full_name=info.get("name", email)[:120], role="student", email_verified=True, google_sub=info["sub"], language=request.lang)
        user.set_unusable_password()
        user.save()
        StudentProfile.objects.create(user=user)
        Subscription.objects.get_or_create(user=user)
    elif not user.google_sub:
        user.google_sub, user.email_verified = info["sub"], True
        user.save()
    login(request, user)
    audit(user, "login_google", request=request)
    return redirect("app_home")


# ---- shared app pages ----------------------------------------------------------
HOME = {"student": "/app/student-home", "teacher": "/app/teacher/", "parent": "/app/parent/", "institution": "/app/institution/", "admin": "/app/admin/"}


@login_required
def app_home(request):
    u = request.user
    if u.role == "student":
        sp = getattr(u, "student_profile", None)
        d = dashboard_data(u, request.lang)
        recs = u.recommendations.filter(dismissed=False)[:5] or engine.build_recommendations(u)
        return render(request, "web/student/dashboard.html", {"d": d, "d_json": json.dumps(d), "recs": recs, "sp": sp, "needs_diag": sp and not sp.diagnostic_done})
    return redirect(HOME.get(u.role, "/"))


@login_required
def profile(request):
    u = request.user
    if request.method == "POST":
        p = request.POST
        u.full_name = p.get("full_name", u.full_name)[:120]
        if p.get("language") in ("en", "ar"):
            u.language = p["language"]
            request.session["lang"] = u.language
        if p.get("theme") in ("light", "dark"):
            u.theme = p["theme"]
        u.save()
        sp = getattr(u, "student_profile", None)
        if sp:
            sp.grade_level = p.get("grade_level", sp.grade_level)[:40]
            sp.goals = p.get("goals", sp.goals)[:500]
            try:
                sp.daily_goal_minutes = min(max(int(p.get("daily_goal_minutes", sp.daily_goal_minutes)), 10), 480)
            except ValueError:
                pass
            sp.share_with_parents = p.get("share_with_parents") == "on"
            sp.save()
        messages.success(request, _t(request, "Profile saved."))
        return redirect("/app/profile/")
    return render(request, "web/profile.html", {"sp": getattr(u, "student_profile", None)})


@login_required
def billing(request):
    u = request.user
    sub, _ = Subscription.objects.get_or_create(user=u)
    return render(request, "web/billing.html", {"plans": PLANS, "sub": sub, "payments": sub.payments.all()[:10], "info": plan_info(u),
                                                 "ai": can_use_ai(u), "quiz": can_start_quiz(u)})


@login_required
def support(request):
    if request.method == "POST":
        SupportTicket.objects.create(user=request.user, email=request.user.email, subject=request.POST.get("subject", "")[:160] or "Support", body=request.POST.get("body", "")[:4000])
        messages.success(request, _t(request, "Ticket created."))
        return redirect("/app/support/")
    return render(request, "web/support.html", {"tickets": request.user.tickets.all()[:20]})


@login_required
def notifications_page(request):
    items = list(request.user.notifications.all()[:50])
    request.user.notifications.filter(read=False).update(read=True)
    return render(request, "web/notifications.html", {"items": items})


# ---- student pages ---------------------------------------------------------------
@role_required(*ST)
def tutor(request):
    from apps.ai.services import MODES
    return render(request, "web/student/tutor.html", {"modes": list(MODES), "subjects": Subject.objects.all(), "ai": can_use_ai(request.user), "llm_on": bool(settings.AI_API_KEY) and settings.AI_PROVIDER != "offline"})


@role_required(*ST)
def diagnostic(request):
    sp = request.user.student_profile
    return render(request, "web/student/runner.html", {"mode": "diagnostic", "topics": Topic.objects.count(), "done": sp.diagnostic_done})


@role_required(*ST)
def quiz(request):
    sel_topic = Topic.objects.filter(pk=request.GET.get("topic") or None).first()
    sel_assign = request.GET.get("assignment")
    top_json = json.dumps({str(s.id): [{"id": t.id, "n": t.name(request.lang) if request.lang == "ar" else t.name_en} for t in s.topics.all()] for s in Subject.objects.prefetch_related("topics")})
    return render(request, "web/student/runner.html", {"mode": "quiz", "top_json": top_json, "subjects": Subject.objects.prefetch_related("topics"), "sel_topic": sel_topic, "assignment_id": sel_assign,
                                                       "ai_on": bool(settings.AI_API_KEY) and settings.AI_PROVIDER != "offline", "quiz": can_start_quiz(request.user)})


@role_required(*ST)
def learn(request):
    done = set(LessonProgress.objects.filter(student=request.user).values_list("lesson__topic_id", flat=True))
    ms = {m.topic_id: m for m in engine.student_mastery(request.user)}
    subs = []
    for s in Subject.objects.prefetch_related("topics"):
        subs.append({"s": s, "topics": [{"t": t, "done": t.id in done, "m": ms.get(t.id)} for t in s.topics.all()]})
    return render(request, "web/student/learn.html", {"subs": subs})


@role_required(*ST)
def topic_page(request, pk):
    t = get_object_or_404(Topic, pk=pk)
    m = TopicMastery.objects.filter(student=request.user, topic=t).first()
    done = set(LessonProgress.objects.filter(student=request.user, lesson__topic=t).values_list("lesson_id", flat=True))
    return render(request, "web/student/topic.html", {"t": t, "lessons": t.lessons.all(), "done": done, "m": m, "materials": LearningMaterial.objects.filter(
        Q(topic=t) & (Q(classroom__enrollments__student=request.user) | Q(classroom__isnull=True))).distinct()})


@role_required(*ST)
@require_POST
def complete_lesson(request, pk):
    l = get_object_or_404(Lesson, pk=pk)
    obj, created = LessonProgress.objects.get_or_create(student=request.user, lesson=l)
    if created:
        request.user.activities.create(kind="lesson", topic=l.topic, seconds=l.minutes * 60)
        engine.refresh_profile(request.user)
    return redirect(f"/app/topic/{l.topic_id}/")


@role_required(*ST)
def planner(request):
    return render(request, "web/student/planner.html", {"subjects": Subject.objects.all(), "today": timezone.localdate().isoformat(), "plan_cap": plan_info(request.user)["plans"]})


@role_required(*ST)
def library(request):
    return render(request, "web/student/library.html", {"subjects": Subject.objects.all(), "max_mb": settings.MAX_UPLOAD_BYTES // 1048576})


@role_required(*ST)
def library_doc(request, pk):
    d = get_object_or_404(UploadedDocument, pk=pk, owner=request.user, hidden=False)
    return render(request, "web/student/doc.html", {"d": d})


@role_required(*ST)
def revision(request):
    plan = plan_info(request.user)
    return render(request, "web/student/revision.html", {"smart": plan["smart_revision"], "stats": engine.memory_retention_stats(request.user)})


@role_required(*ST)
def analytics(request):
    u = request.user
    att = list(QuizAttempt.objects.filter(student=u, finished_at__isnull=False).select_related("assessment").order_by("-finished_at")[:30])
    adv = plan_info(u)["advanced_analytics"]
    d = dashboard_data(u, request.lang)
    mis = {}
    from apps.learning.models import Answer
    for a in Answer.objects.filter(attempt__student=u, is_correct=False).exclude(misconception="").select_related("question__topic"):
        k = (a.question.topic.name(request.lang), a.misconception)
        mis[k] = mis.get(k, 0) + 1
    trend = [{"label": ddate(a.finished_at, "%b %d", request.lang), "score": round((a.score or 0) * 100)} for a in reversed(att[:12])]
    return render(request, "web/student/analytics.html", {"attempts": att, "adv": adv, "d": d, "mastery": mastery_rows(u, request.lang), "trend_json": json.dumps(trend),
                                                          "mis": sorted(([k[0], k[1], n] for k, n in mis.items()), key=lambda x: -x[2])[:8],
                                                          "avg_time": round(sum(a.total_seconds for a in att) / len(att)) if att else 0})


@login_required
def attempt_page(request, pk):
    att = get_object_or_404(QuizAttempt, pk=pk)
    if not can_view_student(request.user, att.student):
        raise PermissionDenied
    from apps.api.views import attempt_payload
    return render(request, "web/attempt.html", {"p": attempt_payload(att, request.lang), "att": att})


@role_required(*ST)
def my_assignments(request):
    u = request.user
    rows = []
    for a in Assignment.objects.filter(classroom__enrollments__student=u).select_related("classroom", "assessment").order_by("-created_at"):
        att = QuizAttempt.objects.filter(student=u, assignment=a, finished_at__isnull=False).order_by("-finished_at").first()
        rows.append({"a": a, "att": att})
    return render(request, "web/student/assignments.html", {"rows": rows, "join_msg": None})


@role_required(*ST)
@require_POST
def join_class(request):
    c = Classroom.objects.filter(join_code=request.POST.get("code", "").strip().upper()).first()
    if c:
        Enrollment.objects.get_or_create(classroom=c, student=request.user)
        messages.success(request, _t(request, "Joined class."))
    else:
        messages.error(request, _t(request, "Class code not found."))
    return redirect("/app/assignments/")


# ---- teacher ---------------------------------------------------------------------
def _class_stats(cls):
    students = list(User.objects.filter(enrollments__classroom=cls).select_related("knowledge_profile", "student_profile"))
    out = []
    week = timezone.now() - timedelta(days=7)
    for s in students:
        kp = getattr(s, "knowledge_profile", None)
        last = s.activities.order_by("-created_at").first()
        score = kp.overall_score if kp else 0
        active7 = s.activities.filter(created_at__gte=week).count()
        struggling = (kp is not None and kp.overall_score and kp.overall_score < 50) or (active7 == 0)
        out.append({"u": s, "score": score, "level": kp.level if kp else "unassessed", "streak": kp.streak_days if kp else 0, "active7": active7,
                    "last": last.created_at if last else None, "struggling": bool(struggling)})
    return sorted(out, key=lambda r: r["score"])


@role_required("teacher", "institution")
def teacher_home(request):
    u = request.user
    if request.method == "POST":
        name = request.POST.get("name", "").strip()[:120]
        if name:
            tp = getattr(u, "teacher_profile", None)
            c = Classroom.objects.create(name=name, teacher=u, subject_id=request.POST.get("subject") or None, institution=tp.institution if tp else None)
            audit(u, "class_created", c.name, request)
            return redirect(f"/app/teacher/class/{c.id}/")
    classes = Classroom.objects.filter(teacher=u).annotate(n=Count("enrollments"))
    return render(request, "web/teacher/home.html", {"classes": classes, "subjects": Subject.objects.all(), "info": plan_info(u)})


@role_required("teacher", "institution")
def teacher_class(request, pk):
    cls = get_object_or_404(Classroom, pk=pk)
    if cls.teacher_id != request.user.id and not request.user.is_platform_admin and not (request.user.role == "institution" and cls.institution and cls.institution.owner_id == request.user.id):
        raise PermissionDenied
    can_edit = cls.teacher_id == request.user.id
    if request.method == "POST" and can_edit:
        act = request.POST.get("action")
        if act == "add_student":
            s = User.objects.filter(email=request.POST.get("email", "").strip().lower(), role="student").first()
            if not s:
                messages.error(request, _t(request, "No student account found with that email. Ask them to register, or share the class code."))
            else:
                Enrollment.objects.get_or_create(classroom=cls, student=s)
                Notification.objects.create(user=s, kind="class", title=f"You were added to {cls.name}", url="/app/assignments/")
                audit(request.user, "student_enrolled", f"{s.email} -> {cls.name}", request)
                messages.success(request, _t(request, "Student added."))
        elif act == "remove_student":
            Enrollment.objects.filter(classroom=cls, student_id=request.POST.get("student")).delete()
        elif act == "assign":
            topic = get_object_or_404(Topic, pk=request.POST.get("topic"))
            try:
                n = min(max(int(request.POST.get("n") or 5), 1), 15)
            except ValueError:
                n = 5
            kind = "exam" if request.POST.get("kind") == "exam" else "quiz"
            notes = []
            if request.POST.get("source") == "ai":
                from apps.ai import services as ai
                qs, eng, notes = ai.generate_questions(request.user, topic, n, ("mcq", "tf", "short"), None, request.lang)
            else:
                qs = list(Question.objects.filter(topic=topic).order_by("?")[:n])
                eng = "question-bank"
            if not qs:
                messages.error(request, _t(request, "No questions available for that topic."))
            else:
                a = Assessment.objects.create(owner=request.user, kind=kind, title=request.POST.get("title") or f"{topic.name_en} {kind}", subject=topic.subject, source="ai" if eng not in ("question-bank", "offline") else "bank",
                                              engine=eng, time_limit_min=int(request.POST.get("minutes") or 0) or None)
                for i, q in enumerate(qs):
                    AssessmentQuestion.objects.create(assessment=a, question=q, position=i)
                due = None
                if request.POST.get("due"):
                    due = timezone.make_aware(timezone.datetime.strptime(request.POST["due"], "%Y-%m-%d")) + timedelta(hours=23, minutes=59)
                asg = Assignment.objects.create(classroom=cls, assessment=a, title=a.title, instructions=request.POST.get("instructions", "")[:500], due_at=due, created_by=request.user)
                for s in User.objects.filter(enrollments__classroom=cls):
                    Notification.objects.create(user=s, kind="assignment", title=f"New assignment: {a.title}", body=f"Class: {cls.name}", url=f"/app/quiz/?assignment={asg.id}")
                messages.success(request, _t(request, "Assignment created.") + (" " + "; ".join(notes) if notes else ""))
        elif act == "material":
            LearningMaterial.objects.create(owner=request.user, classroom=cls, topic_id=request.POST.get("topic") or None, title=request.POST.get("title", "")[:160] or "Material", text=request.POST.get("text", "")[:20000])
            messages.success(request, _t(request, "Material shared with the class."))
        return redirect(f"/app/teacher/class/{cls.id}/")
    stats = _class_stats(cls)
    topic_avg = TopicMastery.objects.filter(student__enrollments__classroom=cls, attempts__gt=0).values("topic__name_en", "topic__name_ar").annotate(avg=Avg("score"), n=Count("id")).order_by("avg")
    asgs = []
    for a in cls.assignments.select_related("assessment").order_by("-created_at"):
        done = a.attempts.filter(finished_at__isnull=False).values("student").distinct().count()
        avg = a.attempts.filter(finished_at__isnull=False).aggregate(x=Avg("score"))["x"]
        asgs.append({"a": a, "done": done, "total": len(stats), "avg": round((avg or 0) * 100)})
    return render(request, "web/teacher/class.html", {"cls": cls, "stats": stats, "topic_avg": [{"name": (r["topic__name_ar"] if request.lang == "ar" and r["topic__name_ar"] else r["topic__name_en"]), "avg": round(r["avg"] * 100), "n": r["n"]} for r in topic_avg],
                                                      "asgs": asgs, "topics": Topic.objects.select_related("subject"), "can_edit": can_edit, "info": plan_info(request.user),
                                                      "class_avg": round(sum(s["score"] for s in stats) / len(stats)) if stats else 0, "materials": cls.materials.all()[:10]})


@login_required
def student_report(request, pk):
    s = get_object_or_404(User, pk=pk, role="student")
    if not can_view_student(request.user, s):
        raise PermissionDenied
    audit(request.user, "view_student_report", s.email, request)
    d = dashboard_data(s, request.lang)
    att = QuizAttempt.objects.filter(student=s, finished_at__isnull=False).select_related("assessment").order_by("-finished_at")[:15]
    asg = []
    if request.user.role == "parent":
        for a in Assignment.objects.filter(classroom__enrollments__student=s).select_related("classroom"):
            done = QuizAttempt.objects.filter(student=s, assignment=a, finished_at__isnull=False).order_by("-finished_at").first()
            asg.append({"a": a, "att": done})
    return render(request, "web/report.html", {"s": s, "d": d, "attempts": att, "mastery": mastery_rows(s, request.lang), "asg": asg, "is_teacher": request.user.role == "teacher" or request.user.is_platform_admin,
                                               "weak": d["weak"], "d_json": json.dumps(d)})


@role_required("teacher")
@require_POST
def give_feedback(request, pk):
    att = get_object_or_404(QuizAttempt, pk=pk)
    if not Enrollment.objects.filter(student=att.student, classroom__teacher=request.user).exists():
        raise PermissionDenied
    att.feedback, att.feedback_by = request.POST.get("feedback", "")[:1000], request.user
    att.save()
    Notification.objects.create(user=att.student, kind="feedback", title=f"Feedback on {att.assessment.title}", body=att.feedback[:200], url=f"/app/attempt/{att.id}/")
    return redirect(request.META.get("HTTP_REFERER") or "/app/teacher/")


# ---- parent -------------------------------------------------------------------------
@role_required("parent")
def parent_home(request):
    links = ParentLink.objects.filter(parent=request.user, active=True).select_related("student__knowledge_profile", "student__student_profile")
    kids = []
    for l in links:
        s = l.student
        ok = can_view_student(request.user, s)
        kp = getattr(s, "knowledge_profile", None)
        kids.append({"link": l, "u": s, "visible": ok, "score": kp.overall_score if kp else 0, "streak": kp.streak_days if kp else 0, "consistency": round((kp.consistency if kp else 0) * 100)})
    return render(request, "web/parent/home.html", {"kids": kids})


@role_required("parent")
@require_POST
def parent_link(request):
    code = request.POST.get("code", "").strip().upper()
    sp = StudentProfile.objects.filter(link_code=code).select_related("user").first()
    if not sp:
        messages.error(request, _t(request, "That link code was not found."))
    else:
        ParentLink.objects.update_or_create(parent=request.user, student=sp.user, defaults={"active": True})
        Notification.objects.create(user=sp.user, kind="parent", title=f"{request.user.full_name} linked as your parent/guardian", body="You can turn off sharing in your profile.", url="/app/profile/")
        audit(request.user, "parent_linked", sp.user.email, request)
        messages.success(request, _t(request, "Child linked."))
    return redirect("/app/parent/")


@role_required("parent")
@require_POST
def parent_unlink(request, pk):
    ParentLink.objects.filter(parent=request.user, pk=pk).update(active=False)
    return redirect("/app/parent/")


# ---- institution --------------------------------------------------------------------
@role_required("institution")
def institution_home(request):
    inst = Institution.objects.filter(owner=request.user).first()
    if request.user.is_platform_admin and not inst:
        inst = Institution.objects.first()
    if not inst:
        inst = Institution.objects.create(name=f"{request.user.full_name}'s school", owner=request.user)
    if request.method == "POST":
        act = request.POST.get("action")
        if act == "add_teacher":
            tu = User.objects.filter(email=request.POST.get("email", "").strip().lower(), role="teacher").first()
            if tu:
                tp, _ = TeacherProfile.objects.get_or_create(user=tu)
                tp.institution = inst
                tp.save()
                audit(request.user, "teacher_added", tu.email, request)
                messages.success(request, _t(request, "Teacher added."))
            else:
                messages.error(request, _t(request, "No teacher account with that email."))
        elif act == "add_student":
            su = User.objects.filter(email=request.POST.get("email", "").strip().lower(), role="student").first()
            if su:
                sp, _ = StudentProfile.objects.get_or_create(user=su)
                sp.institution = inst
                sp.save()
                messages.success(request, _t(request, "Student added."))
            else:
                messages.error(request, _t(request, "No student account with that email."))
        elif act == "rename":
            inst.name = request.POST.get("name", inst.name)[:160]
            inst.save()
        elif act == "request_upgrade":
            sub, _ = Subscription.objects.get_or_create(institution=inst)
            Payment.objects.create(subscription=sub, plan="institution", amount_cents=PLANS["institution"]["price"] * 100, status="requested")
            messages.success(request, _t(request, "Upgrade request recorded for the platform team."))
        return redirect("/app/institution/")
    sub, _ = Subscription.objects.get_or_create(institution=inst)
    classes = Classroom.objects.filter(institution=inst).select_related("teacher").annotate(n=Count("enrollments"))
    rows = []
    for c in classes:
        st = _class_stats(c)
        rows.append({"c": c, "avg": round(sum(s["score"] for s in st) / len(st)) if st else 0, "struggling": sum(1 for s in st if s["struggling"]), "n": len(st)})
    topic = TopicMastery.objects.filter(student__student_profile__institution=inst, attempts__gt=0).values("topic__name_en", "topic__name_ar").annotate(avg=Avg("score")).order_by("avg")
    return render(request, "web/institution.html", {"inst": inst, "sub": sub, "rows": rows, "teachers": User.objects.filter(teacher_profile__institution=inst),
                                                    "n_students": StudentProfile.objects.filter(institution=inst).count(), "plans": PLANS,
                                                    "topic_rows": [{"name": (r["topic__name_ar"] if request.lang == "ar" and r["topic__name_ar"] else r["topic__name_en"]), "avg": round(r["avg"] * 100)} for r in topic],
                                                    "payments": Payment.objects.filter(subscription=sub)[:5]})


# ---- admin ----------------------------------------------------------------------------
def admin_only(fn):
    from functools import wraps

    @wraps(fn)
    @login_required
    def w(request, *a, **kw):
        if not request.user.is_platform_admin:
            raise PermissionDenied
        return fn(request, *a, **kw)
    return w


@admin_only
def admin_home(request):
    now = timezone.now()
    roles = dict(User.objects.values_list("role").annotate(n=Count("id")))
    day = now - timedelta(days=1)
    ai_today = AIUsage.objects.filter(created_at__gte=day)
    return render(request, "web/admin/home.html", {"roles": roles, "users": User.objects.count(), "active7": User.objects.filter(last_login__gte=now - timedelta(days=7)).count(),
                                                   "attempts": QuizAttempt.objects.filter(finished_at__isnull=False).count(), "docs": UploadedDocument.objects.count(),
                                                   "ai24": ai_today.count(), "ai_fail24": ai_today.filter(ok=False).count(), "tickets": SupportTicket.objects.filter(status="open").count(),
                                                   "flagged": UploadedDocument.objects.filter(flagged=True, hidden=False).count(), "inst": Institution.objects.count(),
                                                   "classes": Classroom.objects.count(), "questions": Question.objects.count(), "cards": Flashcard.objects.count(),
                                                   "recent": AuditLog.objects.select_related("actor")[:8], "paid": Subscription.objects.exclude(plan="free").count()})


@admin_only
def admin_users(request):
    if request.method == "POST":
        u = get_object_or_404(User, pk=request.POST.get("user"))
        act = request.POST.get("action")
        if u.pk == request.user.pk:
            messages.error(request, _t(request, "You cannot change your own account here."))
        elif act == "role" and request.POST.get("role") in dict(User.ROLES):
            old = u.role
            u.role = request.POST["role"]
            u.is_staff = u.is_superuser = (u.role == "admin")
            u.save()
            audit(request.user, "role_changed", f"{u.email}: {old} -> {u.role}", request)
        elif act == "toggle":
            u.is_active = not u.is_active
            u.save()
            audit(request.user, "user_activated" if u.is_active else "user_deactivated", u.email, request)
        return redirect(request.META.get("HTTP_REFERER") or "/app/admin/users/")
    q = request.GET.get("q", "").strip()
    qs = User.objects.all().order_by("-date_joined")
    if q:
        qs = qs.filter(Q(email__icontains=q) | Q(full_name__icontains=q))
    if request.GET.get("role"):
        qs = qs.filter(role=request.GET["role"])
    return render(request, "web/admin/users.html", {"users": qs[:100], "q": q, "roles": User.ROLES, "role": request.GET.get("role", "")})


@admin_only
def admin_ai(request):
    since = timezone.now() - timedelta(days=7)
    qs = AIUsage.objects.filter(created_at__gte=since)
    by_feature = qs.values("feature").annotate(n=Count("id"), fails=Count("id", filter=Q(ok=False)), pt=Sum("prompt_tokens"), ct=Sum("completion_tokens"), cost=Sum("cost_usd")).order_by("-n")
    by_engine = qs.values("engine").annotate(n=Count("id"), fails=Count("id", filter=Q(ok=False)), lat=Avg("latency_ms")).order_by("-n")
    top = qs.values("user__email").annotate(n=Count("id")).order_by("-n")[:8]
    errors = qs.filter(ok=False).order_by("-created_at")[:10]
    return render(request, "web/admin/ai.html", {"by_feature": by_feature, "by_engine": by_engine, "top": top, "errors": errors, "total": qs.count(), "cost": qs.aggregate(c=Sum("cost_usd"))["c"] or 0,
                                                 "llm_on": bool(settings.AI_API_KEY) and settings.AI_PROVIDER != "offline", "models": settings.AI_MODEL.split(",") if settings.AI_API_KEY else []})


@admin_only
def admin_audit(request):
    q = request.GET.get("q", "").strip()
    qs = AuditLog.objects.select_related("actor")
    if q:
        qs = qs.filter(Q(action__icontains=q) | Q(target__icontains=q) | Q(actor__email__icontains=q))
    return render(request, "web/admin/audit.html", {"logs": qs[:200], "q": q})


@admin_only
def admin_moderation(request):
    if request.method == "POST":
        d = get_object_or_404(UploadedDocument, pk=request.POST.get("doc"))
        act = request.POST.get("action")
        if act == "hide":
            d.hidden = True
        elif act == "unhide":
            d.hidden, d.flagged = False, False
        elif act == "flag":
            d.flagged = True
        d.save()
        audit(request.user, f"moderation_{act}", f"doc:{d.id} {d.title[:60]}", request)
        return redirect("/app/admin/moderation/")
    docs = UploadedDocument.objects.select_related("owner").order_by("-flagged", "-created_at")
    return render(request, "web/admin/moderation.html", {"docs": docs[:60]})


@admin_only
def admin_support(request):
    if request.method == "POST":
        t = get_object_or_404(SupportTicket, pk=request.POST.get("ticket"))
        t.reply = request.POST.get("reply", "")[:2000]
        t.status = "closed" if request.POST.get("close") else t.status
        t.save()
        if t.user:
            Notification.objects.create(user=t.user, kind="support", title=f"Reply to: {t.subject[:80]}", body=t.reply[:300], url="/app/support/")
        audit(request.user, "ticket_updated", f"#{t.id}", request)
        return redirect("/app/admin/support/")
    return render(request, "web/admin/support.html", {"tickets": SupportTicket.objects.select_related("user")[:60]})


@admin_only
def admin_subscriptions(request):
    if request.method == "POST":
        sub = get_object_or_404(Subscription, pk=request.POST.get("sub"))
        plan = request.POST.get("plan")
        if plan in PLANS:
            old = sub.plan
            sub.plan, sub.status, sub.provider = plan, "active", "manual"
            sub.save()
            Payment.objects.filter(subscription=sub, status="requested", plan=plan).update(status="pending", provider="manual")
            audit(request.user, "plan_granted_manually", f"{sub.user_id or 'inst:' + str(sub.institution_id)}: {old} -> {plan}", request)
        return redirect("/app/admin/subscriptions/")
    subs = Subscription.objects.select_related("user", "institution").order_by("-updated_at")
    return render(request, "web/admin/subscriptions.html", {"subs": subs[:100], "requests": Payment.objects.filter(status="requested").select_related("subscription__user", "subscription__institution")[:20],
                                                            "plans": PLANS, "counts": dict(Subscription.objects.values_list("plan").annotate(n=Count("id")))})


@admin_only
def admin_system(request):
    import platform, shutil, django
    total, used, free = shutil.disk_usage(settings.MEDIA_ROOT if settings.MEDIA_ROOT.exists() else "/")
    checks = [("Database", settings.DATABASES["default"]["ENGINE"].split(".")[-1], True),
              ("Cache", "redis" if settings.CELERY_BROKER_URL else "database table", True),
              ("Background jobs", "Celery + Redis" if settings.CELERY_BROKER_URL else "synchronous (no worker in this deployment)", bool(settings.CELERY_BROKER_URL)),
              ("LLM provider", ("configured: " + settings.AI_BASE_URL.split("//")[-1].split("/")[0]) if settings.AI_API_KEY else "not configured: offline mode", bool(settings.AI_API_KEY)),
              ("Email delivery", "SMTP configured" if settings.EMAIL_CONFIGURED else "not configured (links are not delivered)", settings.EMAIL_CONFIGURED),
              ("Google sign-in", "configured" if settings.GOOGLE_CLIENT_ID else "not configured", bool(settings.GOOGLE_CLIENT_ID)),
              ("Payments", settings.PAYMENT_PROVIDER or "not configured: upgrade requests only", bool(settings.PAYMENT_PROVIDER and settings.STRIPE_SECRET_KEY)),
              ("Deployment mode", settings.DEPLOYMENT_MODE, True)]
    return render(request, "web/admin/system.html", {"checks": checks, "py": platform.python_version(), "dj": django.get_version(), "disk": (round(used / 1e9, 1), round(total / 1e9, 1)),
                                                     "counts": {"users": User.objects.count(), "answers": __import__("apps.learning.models", fromlist=["Answer"]).Answer.objects.count(),
                                                                "chunks": __import__("apps.learning.models", fromlist=["DocChunk"]).DocChunk.objects.count(), "audit": AuditLog.objects.count()},
                                                     "backup": "python manage.py dumpdata --natural-foreign --indent 1 > backup.json (SQLite file copy also works). Postgres: pg_dump. See docs/DEPLOYMENT.md."})
