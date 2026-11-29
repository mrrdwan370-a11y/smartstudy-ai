"""Adaptive learning engine: transparent, configurable mastery model + recommendations + planner + SM-2.

Topic mastery (see docs/ADAPTIVE_ENGINE.md):
  w_i   = difficulty_weight[d_i] * 0.5 ** (age_days_i / evidence_half_life_days)
  c_i   = 1 if correct else 0 (+ speed_bonus when correct faster than the difficulty's fast threshold, capped at 1)
  score = (sum(w_i * c_i) + prior * prior_weight) / (sum(w_i) + prior_weight)
  confidence = sum(w_i) / (sum(w_i) + prior_weight)
  stability grows x stability_growth per consecutive correct answer, resets on a miss
  retention = score * 0.5 ** (days_since_practice / stability_days)
"""
import math
import random
from datetime import timedelta

from django.conf import settings
from django.db.models import Avg, Count, Sum
from django.utils import timezone

from .models import (Answer, Flashcard, KnowledgeProfile, LearningActivity, LearningRecommendation, Question, RevisionSchedule,
                     StudyPlan, StudyTask, Subject, Topic, TopicMastery)

CFG = settings.MASTERY


def update_topic_mastery(student, topic):
    """Recompute TopicMastery from the raw Answer rows (the single source of truth)."""
    now = timezone.now()
    answers = list(Answer.objects.filter(attempt__student=student, question__topic=topic, attempt__finished_at__isnull=False)
                   .select_related("question").order_by("created_at"))
    m, _ = TopicMastery.objects.get_or_create(student=student, topic=topic)
    num = den = 0.0
    streak = 0
    stability = CFG["base_stability_days"]
    seconds = 0
    wrong_by_q = {}
    for a in answers:
        age = max((now - a.created_at).total_seconds() / 86400, 0)
        d = a.question.difficulty
        w = CFG["difficulty_weight"].get(d, 1.0) * 0.5 ** (age / CFG["evidence_half_life_days"])
        c = 1.0 if a.is_correct else 0.0
        if a.is_correct and 0 < a.seconds <= CFG["fast_seconds"].get(d, 30):
            c = min(1.0, c + CFG["speed_bonus"])
        num += w * c
        den += w
        seconds += a.seconds
        if a.is_correct:
            streak += 1
            stability = min(stability * CFG["stability_growth"], 180)
        else:
            streak = 0
            stability = max(CFG["base_stability_days"], stability / 2)
            wrong_by_q[a.question_id] = wrong_by_q.get(a.question_id, 0) + 1
    pw = CFG["prior_weight"]
    m.score = round((num + CFG["prior"] * pw) / (den + pw), 4) if answers else 0.0
    m.confidence = round(den / (den + pw), 4) if answers else 0.0
    m.attempts = len(answers)
    m.correct = sum(1 for a in answers if a.is_correct)
    m.avg_seconds = round(seconds / len(answers), 1) if answers else 0
    m.repeated_mistakes = sum(1 for v in wrong_by_q.values() if v >= 2)
    m.stability_days = round(stability, 2)
    if answers:
        m.last_practiced = max(a.created_at for a in answers)
    m.save()
    refresh_retention(m)
    return m


def refresh_retention(m, now=None):
    now = now or timezone.now()
    if m.last_practiced:
        days = max((now - m.last_practiced).total_seconds() / 86400, 0)
        m.retention = round(m.score * 0.5 ** (days / max(m.stability_days, 0.5)), 4)
    else:
        m.retention = 0
    m.save(update_fields=["retention"])
    return m


def student_mastery(student):
    qs = list(TopicMastery.objects.filter(student=student).select_related("topic__subject"))
    for m in qs:
        refresh_retention(m)
    return qs


def streak_days(student):
    days = set(d.date() for d in LearningActivity.objects.filter(student=student, created_at__gte=timezone.now() - timedelta(days=120))
               .values_list("created_at", flat=True))
    today = timezone.localdate()
    cur = today if today in days else today - timedelta(days=1)
    n = 0
    while cur in days:
        n += 1
        cur -= timedelta(days=1)
    return n


def refresh_profile(student):
    ms = [m for m in student_mastery(student) if m.attempts]
    kp, _ = KnowledgeProfile.objects.get_or_create(student=student)
    if ms:
        tot = sum(m.confidence for m in ms) or 1
        kp.overall_score = round(100 * sum(m.score * m.confidence for m in ms) / tot, 1)
        exp = [a.question.difficulty for a in []]
        agg = Answer.objects.filter(attempt__student=student, seconds__gt=0).aggregate(a=Avg("seconds"))
        kp.learning_speed = round(agg["a"] or 0, 1)
    else:
        kp.overall_score = 0
    since = timezone.now() - timedelta(days=14)
    active = len(set(d.date() for d in LearningActivity.objects.filter(student=student, created_at__gte=since).values_list("created_at", flat=True)))
    kp.consistency = round(active / 14, 2)
    kp.streak_days = streak_days(student)
    s = kp.overall_score
    kp.level = "unassessed" if not ms else "beginner" if s < 40 else "intermediate" if s < 70 else "advanced"
    kp.save()
    return kp


def strong_weak(student):
    ms = [m for m in student_mastery(student) if m.attempts]
    weak = sorted([m for m in ms if m.score < CFG["weak"]], key=lambda m: m.score)
    strong = sorted([m for m in ms if m.score >= CFG["strong"]], key=lambda m: -m.score)
    forgotten = sorted([m for m in ms if m.retention < CFG["forgotten_retention"] and m.score >= CFG["weak"]], key=lambda m: m.retention)
    return weak, strong, forgotten


def target_difficulty(student, topic):
    m = TopicMastery.objects.filter(student=student, topic=topic).first()
    if not m or not m.attempts:
        return 2
    return 1 if m.score < 0.45 else 2 if m.score < 0.75 else 3


def pick_questions(student, topics, n, exclude_recent=True):
    """Adaptive selection: difficulty follows mastery; prefers questions previously missed, then unseen."""
    picked = []
    per = max(1, math.ceil(n / max(len(topics), 1)))
    for t in topics:
        want = target_difficulty(student, t)
        qs = list(Question.objects.filter(topic=t))
        seen_ok = set(Answer.objects.filter(attempt__student=student, question__topic=t, is_correct=True).values_list("question_id", flat=True))
        seen_bad = set(Answer.objects.filter(attempt__student=student, question__topic=t, is_correct=False).values_list("question_id", flat=True))
        def key(q):
            return (0 if q.id in seen_bad and q.id not in seen_ok else 1 if q.id not in seen_ok and q.id not in seen_bad else 2,
                    abs(q.difficulty - want), random.random())
        qs.sort(key=key)
        picked += qs[:per]
    random.shuffle(picked)
    return picked[:n]


def build_recommendations(student):
    LearningRecommendation.objects.filter(student=student, dismissed=False).delete()
    recs = []
    weak, strong, forgotten = strong_weak(student)
    sp = getattr(student, "student_profile", None)
    if sp and not sp.diagnostic_done:
        recs.append(("diagnostic", None, "Take the diagnostic assessment", "We need evidence across several topics before building your plan.", 95, "/app/diagnostic/"))
    for m in weak[:3]:
        recs.append(("practice", m.topic, f"Practice {m.topic.name_en}", f"Mastery is {round(m.score*100)}% (below {round(CFG['weak']*100)}%)"
                     + (f"; {m.repeated_mistakes} repeated mistakes" if m.repeated_mistakes else ""), 80 - int(m.score * 30), f"/app/quiz/?topic={m.topic_id}"))
    for m in forgotten[:2]:
        recs.append(("revision", m.topic, f"Refresh {m.topic.name_en}", f"Predicted recall has dropped to {round(m.retention*100)}%", 70, f"/app/quiz/?topic={m.topic_id}"))
    due = Flashcard.objects.filter(student=student, due_at__lte=timezone.now()).count()
    if due:
        recs.append(("flashcards", None, f"Review {due} due flashcards", "Spaced repetition: reviewing now keeps them in long-term memory.", 75, "/app/revision/"))
    touched = set(TopicMastery.objects.filter(student=student, attempts__gt=0).values_list("topic_id", flat=True))
    nxt = [t for t in Topic.objects.select_related("subject").order_by("subject", "order")
           if t.id not in touched and all(p.id in touched and TopicMastery.objects.filter(student=student, topic=p, score__gte=CFG["weak"]).exists() for p in t.prerequisites.all())]
    for t in nxt[:2]:
        recs.append(("new", t, f"Start {t.name_en}", "Prerequisites are covered; this is the natural next topic.", 40, f"/app/topic/{t.id}/"))
    for kind, topic, title, reason, prio, url in recs:
        LearningRecommendation.objects.create(student=student, kind=kind, topic=topic, title=title, reason=reason, priority=prio, url=url)
    return list(LearningRecommendation.objects.filter(student=student, dismissed=False)[:6])


def schedule_revisions(student):
    """Create topic revision entries for topics whose predicted retention fell below the threshold."""
    _, _, forgotten = strong_weak(student)
    n = 0
    for m in forgotten:
        obj, created = RevisionSchedule.objects.get_or_create(student=student, topic=m.topic, done=False,
                                                              defaults={"due_at": timezone.now(), "reason": f"retention {round(m.retention*100)}%"})
        n += created
    return n


def record_answers_and_update(student, attempt):
    topics = {a.question.topic for a in attempt.answers.select_related("question__topic")}
    for t in topics:
        update_topic_mastery(student, t)
    refresh_profile(student)
    schedule_revisions(student)
    build_recommendations(student)


# --- SM-2 spaced repetition -------------------------------------------------
def review_card(card, quality):
    """quality 0..5 (SM-2). <3 is a lapse."""
    now = timezone.now()
    if quality < 3:
        card.repetitions = 0
        card.interval_days = 0.007 if quality == 0 else 0.02   # ~10-30 minutes: relearn this session
        card.lapses += 1
    else:
        if card.repetitions == 0:
            card.interval_days = 1
        elif card.repetitions == 1:
            card.interval_days = 6
        else:
            card.interval_days = round(card.interval_days * card.ease, 2)
        card.repetitions += 1
    card.ease = max(1.3, card.ease + 0.1 - (5 - quality) * (0.08 + (5 - quality) * 0.02))
    card.last_reviewed = now
    card.due_at = now + timedelta(days=card.interval_days)
    card.save()
    return card


def memory_retention_stats(student):
    cards = Flashcard.objects.filter(student=student)
    total = cards.count()
    mature = cards.filter(interval_days__gte=21).count()
    return {"total": total, "due": cards.filter(due_at__lte=timezone.now()).count(), "mature": mature,
            "learning": cards.filter(repetitions__gt=0, interval_days__lt=21).count(), "new": cards.filter(repetitions=0, lapses=0).count(),
            "lapses": cards.aggregate(s=Sum("lapses"))["s"] or 0}


# --- Study planner ----------------------------------------------------------
def generate_plan(student, daily_minutes=45, days=7, exam_date=None, priorities=None, title=None):
    """Greedy, explainable planner: fills each day's minute budget with (1) due revisions, (2) weakest topics weighted by
    subject priority, (3) a quiz every third day, (4) new topics whose prerequisites are met. Auto tasks are marked `auto`."""
    today = timezone.localdate()
    end = today + timedelta(days=days - 1)
    if exam_date and exam_date < end:
        end = max(exam_date, today)
    priorities = {str(k): int(v) for k, v in (priorities or {}).items()}
    plan = StudyPlan.objects.create(student=student, title=title or f"Plan for {today:%b %d}", start_date=today, end_date=end,
                                    daily_minutes=daily_minutes, exam_date=exam_date, priorities=priorities)
    _fill_plan(student, plan)
    return plan


def _fill_plan(student, plan):
    ms = {m.topic_id: m for m in student_mastery(student)}
    topics = list(Topic.objects.select_related("subject").order_by("subject", "order"))
    def need(t):
        m = ms.get(t.id)
        base = 1.0 if not m or not m.attempts else (1 - m.score) * 0.7 + (1 - m.retention) * 0.3
        return base * (0.6 + 0.2 * int(plan.priorities.get(str(t.subject_id), 3)))
    ranked = sorted(topics, key=lambda t: -need(t))
    deadline_boost = bool(plan.exam_date)
    day = plan.start_date
    i = 0
    n_days = (plan.end_date - plan.start_date).days + 1
    while day <= plan.end_date:
        budget = plan.daily_minutes
        if i % 3 == 2 and ranked:
            t = ranked[i % min(len(ranked), 5)]
            StudyTask.objects.create(plan=plan, title=f"Quiz: {t.name_en}", kind="quiz", topic=t, due_date=day, minutes=15, auto=True,
                                     reason="Check progress every third day")
            budget -= 15
        due_cards = Flashcard.objects.filter(student=student, due_at__lte=timezone.now() + timedelta(days=i)).count()
        if due_cards and budget >= 10:
            StudyTask.objects.create(plan=plan, title=f"Review {min(due_cards, 25)} flashcards", kind="revision", due_date=day, minutes=10,
                                     auto=True, reason="Spaced-repetition cards coming due")
            budget -= 10
        k = 0
        while budget >= 15 and k < 3 and ranked:
            t = ranked[(i + k) % len(ranked)]
            m = ms.get(t.id)
            if not m or not m.attempts:
                kind, title, reason = "lesson", f"Learn: {t.name_en}", "Not yet assessed or studied"
            elif m.score < CFG["weak"]:
                kind, title, reason = "practice", f"Practice: {t.name_en}", f"Mastery {round(m.score*100)}%: weak area"
            elif m.retention < CFG["forgotten_retention"]:
                kind, title, reason = "revision", f"Revise: {t.name_en}", f"Predicted recall {round(m.retention*100)}%"
            else:
                kind, title, reason = "practice", f"Stretch: {t.name_en}", f"Mastery {round(m.score*100)}%: harder questions"
            mins = min(budget, 25 if kind != "lesson" else 20)
            if deadline_boost and plan.exam_date:
                reason += f" (exam in {(plan.exam_date - day).days}d)"
            StudyTask.objects.create(plan=plan, title=title, kind=kind, topic=t, due_date=day, minutes=mins, auto=True, reason=reason)
            budget -= mins
            k += 1
        day += timedelta(days=1)
        i += 1


def adjust_plan(student, plan):
    """Re-plan remaining auto tasks from the latest mastery; manual tasks and completed tasks are kept."""
    today = timezone.localdate()
    plan.tasks.filter(auto=True, done=False, due_date__gte=today).delete()
    plan.start_date = today
    _fill_plan(student, plan)
    return plan
