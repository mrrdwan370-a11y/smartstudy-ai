import json
import os

import pytest
from django.core.management import call_command

os.environ.setdefault("AI_API_KEY", "")


@pytest.fixture(scope="session")
def django_db_setup(django_db_setup, django_db_blocker, tmp_path_factory):
    with django_db_blocker.unblock():
        out = tmp_path_factory.mktemp("seed") / "pw.json"
        call_command("seed_demo", out=str(out), verbosity=0)
        pytest.PW = json.load(open(out))


@pytest.fixture
def client_as(client, db):
    def _login(role):
        email, pw = pytest.PW[role]
        assert client.login(username=email, password=pw)
        return client
    return _login
