import json
import random
import secrets
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import (Classroom, Enrollment, Institution, ParentLink, ParentProfile, StudentProfile, SupportTicket,
                                  TeacherProfile, User)
from apps.billing.models import Subscription
from apps.learning import engine
from apps.learning.grading import finish_attempt
from apps.learning.models import (Assessment, AssessmentQuestion, Assignment, Flashcard, Lesson, LessonProgress, Question, QuizAttempt, StudyPlan,
                                  Subject, Topic)
from apps.learning.seed_data import SUBJECTS


def seed_content():
    """Idempotent: curated subjects, topics, lessons and question bank."""
    prev = {}
    for s in SUBJECTS:
        sub, _ = Subject.objects.update_or_create(slug=s["slug"], defaults=dict(name_en=s["en"], name_ar=s["ar"], icon=s["icon"], color=s["color"]))
        last = None
        for i, t in enumerate(s["topics"]):
            top, _ = Topic.objects.update_or_create(subject=sub, slug=t["slug"], defaults=dict(name_en=t["en"], name_ar=t["ar"], order=i))
            if last:
                top.prerequisites.add(last)
            last = top
            te, ta, be, ba = t["lesson"][0], t["lesson"][1], t["lesson"][2], t["lesson"][3]
            Lesson.objects.update_or_create(topic=top, order=0, defaults=dict(title_en=te, title_ar=ta, body_en=be, body_ar=ba, minutes=8))
            for (kind, diff, qen, qar, opts, ans, expl, mis) in t["q"]:
                Question.objects.update_or_create(topic=top, text_en=qen, defaults=dict(
                    subject=sub, kind=kind, difficulty=diff, text_ar=qar, options=opts, answer=str(ans), accepted=[str(ans)] if kind == "short" else [],
                    explanation_en=expl, misconceptions={str(k): v for k, v in mis.items()}, source="bank"))


def make_user(email, name, role, pw, **kw):
    u, created = User.objects.get_or_create(email=email, defaults=dict(full_name=name, role=role, email_verified=True, is_demo=True, **kw))
    u.full_name, u.role, u.is_demo, u.email_verified = name, role, True, True
    for k, v in kw.items():
        setattr(u, k, v)
    if role == "admin":
        u.is_staff = u.is_superuser = True
    u.set_password(pw)
    u.save()
    Subscription.objects.get_or_create(user=u)
    return u


def simulate(student, skill, days=21, seed=0):
    """Back-dated real attempts graded by the real engine; correctness drawn from per-topic skill. Labelled demo data."""
    rnd = random.Random(seed)
    now = timezone.now()
    topics = list(Topic.objects.all())
    for d in range(days, -1, -1):
        if rnd.random() < 0.28:
            continue
        t = rnd.choice(topics)
        qs = list(Question.objects.filter(topic=t))
        rnd.shuffle(qs)
        qs = qs[:4]
        a = Assessment.objects.create(owner=None, kind="quiz", title=f"Quiz: {t.name_en}", subject=t.subject, source="bank")
        for i, q in enumerate(qs):
            AssessmentQuestion.objects.create(assessment=a, question=q, position=i)
        when = now - timedelta(days=d, hours=rnd.randint(0, 6))
        att = QuizAttempt.objects.create(student=student, assessment=a, started_at=when)
        p = skill.get(t.slug, 0.6)
        resp = {}
        for q in qs:
            p_q = max(0.1, min(0.95, p - (q.difficulty - 2) * 0.18))
            if rnd.random() < p_q:
                r = q.answer if q.kind in ("mcq", "tf") else q.answer
            else:
                wrong = [str(i) for i in range(len(q.options)) if str(i) != q.answer] if q.options else ["0"]
                r = rnd.choice(wrong)
            resp[str(q.id)] = {"r": r, "s": rnd.randint(8, 70)}
        finish_attempt(att, resp, sum(v["s"] for v in resp.values()))
        # back-date everything the engine stamped with "now"
        att.finished_at = when + timedelta(minutes=5)
        att.save()
        att.answers.update(created_at=when + timedelta(minutes=5))
        student.activities.filter(meta__attempt=att.id).update(created_at=when + timedelta(minutes=5))
    # lessons + cards
    for l in Lesson.objects.all()[: int(len(topics) * 0.6)]:
        LessonProgress.objects.get_or_create(student=student, lesson=l)
        student.activities.create(kind="lesson", topic=l.topic, seconds=rnd.randint(240, 600), created_at=now - timedelta(days=rnd.randint(0, 14)))
    for t in topics[:3]:
        for j in range(4):
            c = Flashcard.objects.create(student=student, topic=t, front=f"{t.name_en}: key idea {j+1}", back=f"Review the lesson on {t.name_en}.",
                                         source="manual", due_at=now - timedelta(hours=j))
    engine.refresh_profile(student)
    engine.schedule_revisions(student)
    engine.build_recommendations(student)


class Command(BaseCommand):
    help = "Seed curated content and demo accounts. Passwords are random and written to --out (JSON), never printed."

    def add_arguments(self, p):
        p.add_argument("--out", default="")
        p.add_argument("--content-only", action="store_true")

    @transaction.atomic
    def handle(self, *a, **o):
        seed_content()
        if o["content_only"]:
            return
        pw = {r: secrets.token_urlsafe(12) for r in ("student", "teacher", "parent", "institution", "admin")}
        admin = make_user("admin@smartstudy.demo", "Platform Admin", "admin", pw["admin"])
        owner = make_user("institution@smartstudy.demo", "Dr. Laila Hassan", "institution", pw["institution"])
        inst, _ = Institution.objects.get_or_create(name="Nile Academy (demo)", defaults=dict(owner=owner, country="Egypt"))
        Subscription.objects.update_or_create(institution=inst, defaults=dict(plan="institution", status="active", provider="demo"))
        teacher = make_user("teacher@smartstudy.demo", "Mr. Karim Nabil", "teacher", pw["teacher"])
        TeacherProfile.objects.get_or_create(user=teacher, defaults=dict(institution=inst, bio="Math and Physics"))
        student = make_user("student@smartstudy.demo", "Sara Ahmed", "student", pw["student"], birth_date=timezone.localdate().replace(year=timezone.localdate().year - 15), language="en")
        sp, _ = StudentProfile.objects.get_or_create(user=student, defaults=dict(institution=inst, grade_level="Grade 9", goals="Improve physics and prepare for the math exam"))
        sp.institution, sp.diagnostic_done = inst, True
        sp.save()
        parent = make_user("parent@smartstudy.demo", "Hana Ahmed", "parent", pw["parent"])
        ParentProfile.objects.get_or_create(user=parent)
        ParentLink.objects.get_or_create(parent=parent, student=student)
        cls, _ = Classroom.objects.get_or_create(name="Grade 9 Science and Math", teacher=teacher, defaults=dict(institution=inst))
        Enrollment.objects.get_or_create(classroom=cls, student=student)
        skills = [("Sara Ahmed", student, {"linear-equations": .85, "fractions": .6, "geometry": .75, "motion": .4, "forces": .35, "energy": .5, "variables-logic": .8, "loops-functions": .7, "data-structures": .55})]
        names = ["Youssef Adel", "Mariam Tarek", "Ali Hossam", "Nour Samir", "Farah Wael", "Hassan Gamal", "Salma Reda"]
        topics = [t.slug for t in Topic.objects.all()]
        rnd = random.Random(7)
        for i, n in enumerate(names):
            u = make_user(f"demo.student{i+1}@smartstudy.demo", n, "student", secrets.token_urlsafe(14), birth_date=timezone.localdate().replace(year=timezone.localdate().year - 15))
            StudentProfile.objects.get_or_create(user=u, defaults=dict(institution=inst, grade_level="Grade 9", diagnostic_done=True))
            Enrollment.objects.get_or_create(classroom=cls, student=u)
            base = rnd.choice([0.4, 0.55, 0.7, 0.85])
            skills.append((n, u, {t: max(0.2, min(0.95, base + rnd.uniform(-0.2, 0.2))) for t in topics}))
        for i, (n, u, sk) in enumerate(skills):
            if not u.attempts.exists():
                simulate(u, sk, days=21 if i == 0 else 14, seed=i + 1)
        if not StudyPlan.objects.filter(student=student).exists():
            engine.generate_plan(student, daily_minutes=60, days=7, exam_date=timezone.localdate() + timedelta(days=21), title="Exam prep: next 7 days")
        if not Assignment.objects.filter(classroom=cls).exists():
            t = Topic.objects.get(slug="forces")
            a = Assessment.objects.create(owner=teacher, kind="quiz", title="Newton's laws check", subject=t.subject, source="bank")
            for i, q in enumerate(Question.objects.filter(topic=t)):
                AssessmentQuestion.objects.create(assessment=a, question=q, position=i)
            Assignment.objects.create(classroom=cls, assessment=a, title="Newton's laws check", instructions="Complete before Thursday.", created_by=teacher,
                                      due_at=timezone.now() + timedelta(days=3))
        SupportTicket.objects.get_or_create(subject="How do I link my child's account?", defaults=dict(email="parent@smartstudy.demo", body="Where do I enter the link code?"))
        if o["out"]:
            with open(o["out"], "w") as f:
                json.dump({"student": ["student@smartstudy.demo", pw["student"]], "teacher": ["teacher@smartstudy.demo", pw["teacher"]],
                           "parent": ["parent@smartstudy.demo", pw["parent"]], "institution": ["institution@smartstudy.demo", pw["institution"]],
                           "admin": ["admin@smartstudy.demo", pw["admin"]]}, f)
            self.stdout.write("demo accounts written to " + o["out"])
