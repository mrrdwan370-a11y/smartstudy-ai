from django.utils import timezone

from .models import PLANS, Subscription


def plan_key(user):
    sub = getattr(user, "subscription", None) if user.is_authenticated else None
    if sub and sub.status == "active" and sub.plan != "free":
        return sub.plan
    sp = getattr(user, "student_profile", None)
    tp = getattr(user, "teacher_profile", None)
    inst = (sp.institution if sp else None) or (tp.institution if tp else None)
    if inst is not None:
        isub = getattr(inst, "subscription", None)
        if isub and isub.status == "active" and isub.plan == "institution":
            return "institution"
    if user.role in ("institution",) or user.is_platform_admin:
        return "institution"
    return "free"


def plan_info(user):
    k = plan_key(user)
    return {"key": k, **PLANS[k]}


def ai_used_today(user):
    from apps.ai.models import AIUsage
    start = timezone.localtime().replace(hour=0, minute=0, second=0, microsecond=0)
    return AIUsage.objects.filter(user=user, created_at__gte=start, feature__in=["tutor", "quiz", "summary", "flashcards", "doc_qa"]).exclude(feature="blocked").count()


def can_use_ai(user):
    info = plan_info(user)
    used = ai_used_today(user)
    return used < info["ai_per_day"], used, info["ai_per_day"]


def quizzes_today(user):
    from apps.learning.models import QuizAttempt
    start = timezone.localtime().replace(hour=0, minute=0, second=0, microsecond=0)
    return QuizAttempt.objects.filter(student=user, started_at__gte=start).count()


def can_start_quiz(user):
    info = plan_info(user)
    n = quizzes_today(user)
    return n < info["quizzes_per_day"], n, info["quizzes_per_day"]
