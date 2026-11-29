import pytest

PUBLIC = ["/", "/login/", "/register/", "/privacy/", "/password-reset/", "/api/v1/docs/"]
STUDENT = ["/app/", "/app/tutor/", "/app/diagnostic/", "/app/quiz/", "/app/learn/", "/app/planner/", "/app/library/", "/app/revision/", "/app/analytics/",
           "/app/assignments/", "/app/profile/", "/app/billing/", "/app/support/", "/app/notifications/", "/app/topic/1/"]
ADMIN = ["/app/admin/", "/app/admin/users/", "/app/admin/ai/", "/app/admin/audit/", "/app/admin/moderation/", "/app/admin/support/", "/app/admin/subscriptions/", "/app/admin/system/"]


@pytest.mark.django_db
@pytest.mark.parametrize("path", PUBLIC)
def test_public_pages(client, path):
    assert client.get(path).status_code in (200,)


@pytest.mark.django_db
@pytest.mark.parametrize("lang", ["en", "ar"])
@pytest.mark.parametrize("path", STUDENT)
def test_student_pages(client_as, path, lang):
    c = client_as("student")
    c.cookies["lang"] = lang
    r = c.get(path)
    assert r.status_code == 200, path
    if lang == "ar":
        assert b'dir="rtl"' in r.content


@pytest.mark.django_db
@pytest.mark.parametrize("path", ADMIN)
def test_admin_pages(client_as, path):
    assert client_as("admin").get(path).status_code == 200


@pytest.mark.django_db
def test_role_pages(client_as, client):
    assert client_as("teacher").get("/app/teacher/").status_code == 200
    assert client.get("/app/teacher/class/1/").status_code == 200
    client.logout()
    assert client_as("parent").get("/app/parent/").status_code == 200
    client.logout()
    assert client_as("institution").get("/app/institution/").status_code == 200


@pytest.mark.django_db
def test_rbac(client_as, client):
    c = client_as("student")
    assert c.get("/app/admin/").status_code == 403
    assert c.get("/app/teacher/").status_code == 403
    assert c.get("/app/parent/").status_code == 403
    c.logout()
    assert client.get("/app/").status_code == 302
    assert client.get("/api/v1/dashboard/").status_code in (401, 403)
