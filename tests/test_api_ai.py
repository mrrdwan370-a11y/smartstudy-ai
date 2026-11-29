import json
from unittest import mock

import pytest

from apps.ai import services as ai
from apps.ai.providers import LLMError
from apps.learning.models import Topic


def post(c, path, data=None, **kw):
    return c.post("/api/v1/" + path, data=json.dumps(data or {}), content_type="application/json", **kw)


@pytest.mark.django_db
def test_quiz_flow_end_to_end(client_as):
    c = client_as("student")
    r = post(c, "assessments/start/", {"kind": "quiz", "topic_id": Topic.objects.get(slug="fractions").id, "n": 4, "kinds": ["mcq", "tf", "short"]})
    assert r.status_code == 200, r.content
    d = r.json()
    ans = {q["id"]: {"r": "0", "s": 5} for q in d["questions"]}
    r2 = post(c, f"attempts/{d['attempt_id']}/submit/", {"answers": ans, "total_seconds": 30})
    assert r2.status_code == 200 and "score" in r2.json() and r2.json()["items"]
    assert post(c, f"attempts/{d['attempt_id']}/submit/", {"answers": ans}).status_code == 409


@pytest.mark.django_db
def test_diagnostic_covers_all_topics(client_as):
    c = client_as("student")
    d = post(c, "assessments/start/", {"kind": "diagnostic"}).json()
    assert len({q["topic"] for q in d["questions"]}) == Topic.objects.count()


@pytest.mark.django_db
def test_tutor_offline_is_labelled_not_faked(client_as, settings):
    settings.AI_API_KEY = ""
    c = client_as("student")
    cid = post(c, "tutor/conversations/", {"mode": "step"}).json()["id"]
    r = post(c, f"tutor/conversations/{cid}/messages/", {"text": "Explain Newton's second law F = m a"}).json()
    assert r["assistant"]["engine"] == "offline" and "Offline" in r["assistant"]["content"]
    assert r["assistant"]["sources"]  # grounded in the seeded lesson


@pytest.mark.django_db
def test_tutor_uses_llm_when_available(client_as):
    c = client_as("student")
    cid = post(c, "tutor/conversations/", {}).json()["id"]
    with mock.patch("apps.ai.services.call_llm", return_value=("Step 1: ... [1]", "mock / model")):
        r = post(c, f"tutor/conversations/{cid}/messages/", {"text": "Explain forces"}).json()
    assert r["assistant"]["engine"] == "mock / model"


def test_ai_question_validation():
    good = {"question": "What is 2 + 2 equal to in base ten?", "options": ["3", "4", "5", "6"], "answer_index": 1, "difficulty": 1, "explanation": "2+2=4"}
    assert ai.validate_ai_question(good, "mcq")
    assert not ai.validate_ai_question({**good, "answer_index": 9}, "mcq")
    assert not ai.validate_ai_question({**good, "options": ["3", "3", "5", "6"]}, "mcq")
    assert not ai.validate_ai_question({**good, "question": "short"}, "mcq")
    assert ai.validate_ai_question({"question": "Name the powerhouse of the cell.", "answer": "Mitochondria", "accepted": ["mitochondrion"]}, "short")


@pytest.mark.django_db
def test_ai_generation_validates_and_falls_back(client_as):
    from apps.accounts.models import User
    u = User.objects.get(email="student@smartstudy.demo")
    t = Topic.objects.get(slug="fractions")
    payload = json.dumps({"questions": [
        {"type": "mcq", "question": "What is half of one quarter as a fraction?", "options": ["1/8", "1/4", "1/2", "2/8"], "answer_index": 0, "difficulty": 2, "explanation": "1/4 / 2 = 1/8"},
        {"type": "mcq", "question": "Broken question with a bad index here", "options": ["a", "b", "c", "d"], "answer_index": 7}]})
    with mock.patch("apps.ai.services.call_llm", return_value=(payload, "mock")):
        qs, eng, notes = ai.generate_questions(u, t, 2, ("mcq",))
    assert eng == "mock" and any(q.source == "ai" for q in qs) and any("rejected" in n for n in notes)
    with mock.patch("apps.ai.services.call_llm", side_effect=LLMError("429")):
        qs, eng, notes = ai.generate_questions(u, t, 3, ("mcq", "tf", "short"))
    assert eng in ("question-bank", "offline") and notes


@pytest.mark.django_db
def test_upload_rules_and_rag(client_as):
    from django.core.files.uploadedfile import SimpleUploadedFile
    c = client_as("student")
    bad = c.post("/api/v1/documents/", {"file": SimpleUploadedFile("evil.exe", b"MZ...")})
    assert bad.status_code == 400
    fake = c.post("/api/v1/documents/", {"file": SimpleUploadedFile("a.pdf", b"not a pdf")})
    assert fake.status_code == 400
    note = ("Photosynthesis is the process plants use to turn sunlight, water and carbon dioxide into glucose and oxygen.\n\n"
            "Mitochondria are the organelles that release energy from glucose in a process called cellular respiration.")
    r = c.post("/api/v1/documents/", {"title": "Bio notes", "text": note}).json()
    assert r["status"] == "ready" and r["chunks"] >= 1
    hits = c.get("/api/v1/documents/?q=photosynthesis").json()
    assert any(d["title"] == "Bio notes" for d in hits)
    ask = post(c, f"documents/{r['id']}/ask/", {"question": "What does photosynthesis produce?"}).json()
    assert ask["sources"] and "glucose" in ask["answer"].lower()


@pytest.mark.django_db
def test_free_plan_limits_and_checkout_never_marks_paid(client_as, settings):
    settings.PAYMENT_PROVIDER = ""
    c = client_as("student")
    r = post(c, "billing/checkout/", {"plan": "pro"}).json()
    assert r.get("requested") and "not configured" in r["message"]
    from apps.billing.models import Payment, Subscription
    assert not Payment.objects.filter(status="paid").exists()
    assert Subscription.objects.get(user__email="student@smartstudy.demo").plan == "free"


@pytest.mark.django_db
def test_stripe_webhook_requires_valid_signature(client, settings):
    settings.STRIPE_WEBHOOK_SECRET = "whsec_test"
    r = client.post("/api/v1/billing/webhook/", data="{}", content_type="application/json", HTTP_STRIPE_SIGNATURE="t=1,v1=bad")
    assert r.status_code == 400


@pytest.mark.django_db
def test_login_throttle(client, db):
    for _ in range(9):
        client.post("/login/", {"email": "nobody@x.test", "password": "bad"})
    r = client.post("/login/", {"email": "nobody@x.test", "password": "bad"})
    assert b"Too many" in r.content


@pytest.mark.django_db
def test_dyn_localises_generated_strings():
    from apps.web.dyn import dyn, ddate
    import datetime
    assert dyn("Review 12 due flashcards", "ar") == "راجع ١٢ بطاقة مستحقة"
    assert dyn("Review 12 due flashcards", "en") == "Review 12 due flashcards"
    assert dyn("Mastery 30%: weak area (exam in 3d)", "ar").startswith("الإتقان ٣٠٪")
    assert "Mon" not in ddate(datetime.date(2026, 11, 30), "%a %b %d", "ar")
    assert not any(c.isascii() and c.isalpha() for c in dyn("Mastery is 30% (below 50%); 2 repeated mistakes", "ar"))


@pytest.mark.django_db
def test_plans_api_arabic(client_as):
    c = client_as("student")
    c.post("/api/v1/plans/", data=json.dumps({"daily_minutes": 45, "days": 3}), content_type="application/json")
    c.cookies["lang"] = "ar"
    r = c.get("/api/v1/plans/")
    assert r.status_code == 200
