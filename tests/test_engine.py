import json
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.accounts.models import User, ParentLink
from apps.accounts.permissions import can_view_student
from apps.learning import engine
from apps.learning.grading import grade
from apps.learning.models import Flashcard, Question, Topic, TopicMastery, Answer


def student():
    return User.objects.get(email="student@smartstudy.demo")


@pytest.mark.django_db
def test_mastery_is_computed_from_answers():
    s = student()
    t = Topic.objects.get(slug="forces")
    m = engine.update_topic_mastery(s, t)
    n = Answer.objects.filter(attempt__student=s, question__topic=t).count()
    assert m.attempts == n and 0 <= m.score <= 1 and 0 <= m.confidence <= 1


@pytest.mark.django_db
def test_mastery_increases_with_correct_answers_and_decays():
    from django.conf import settings
    s = User.objects.create_user("x1@t.test", "pw12345678", full_name="X", role="student")
    t = Topic.objects.get(slug="motion")
    from apps.learning.models import Assessment, AssessmentQuestion, QuizAttempt
    from apps.learning.grading import finish_attempt
    qs = list(Question.objects.filter(topic=t))
    a = Assessment.objects.create(kind="quiz", title="t")
    for i, q in enumerate(qs):
        AssessmentQuestion.objects.create(assessment=a, question=q, position=i)
    att = QuizAttempt.objects.create(student=s, assessment=a)
    finish_attempt(att, {str(q.id): {"r": q.answer, "s": 10} for q in qs}, 50)
    m = TopicMastery.objects.get(student=s, topic=t)
    assert m.score > 0.7
    before = m.retention
    m.last_practiced = timezone.now() - timedelta(days=30)
    m.save()
    engine.refresh_retention(m)
    assert m.retention < before


@pytest.mark.django_db
def test_grading():
    q = Question.objects.filter(kind="short").first()
    assert grade(q, q.answer)[0]
    assert not grade(q, "definitely wrong")[0]
    mc = Question.objects.filter(kind="mcq").first()
    assert grade(mc, mc.answer)[0]


@pytest.mark.django_db
def test_sm2_intervals():
    s = student()
    c = Flashcard.objects.create(student=s, front="a", back="b")
    engine.review_card(c, 4)
    assert c.interval_days == 1
    engine.review_card(c, 4)
    assert c.interval_days == 6
    engine.review_card(c, 4)
    assert c.interval_days > 6
    engine.review_card(c, 1)
    assert c.repetitions == 0 and c.lapses == 1 and c.interval_days < 1


@pytest.mark.django_db
def test_plan_generation_and_adjust():
    s = student()
    p = engine.generate_plan(s, 60, 5, None, {}, "test")
    assert p.tasks.count() >= 5 and all(t.minutes <= 60 for t in p.tasks.all())
    p.tasks.create(title="mine", due_date=timezone.localdate(), minutes=10)
    engine.adjust_plan(s, p)
    assert p.tasks.filter(title="mine").exists()


@pytest.mark.django_db
def test_parent_privacy():
    s = student()
    parent = User.objects.get(email="parent@smartstudy.demo")
    other = User.objects.create_user("p2@t.test", "pw12345678", full_name="P2", role="parent")
    assert can_view_student(parent, s) and not can_view_student(other, s)
    s.student_profile.share_with_parents = False
    s.student_profile.save()
    assert not can_view_student(parent, s)
    s.student_profile.share_with_parents = True
    s.student_profile.save()
    teacher = User.objects.get(email="teacher@smartstudy.demo")
    stranger = User.objects.create_user("t2@t.test", "pw12345678", full_name="T2", role="teacher")
    assert can_view_student(teacher, s) and not can_view_student(stranger, s)
