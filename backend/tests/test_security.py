import pytest

from app.config import Settings
from app.main import find_frontend_file
from app.models import User, UserRole
from app.auth import get_password_hash
from app.routers import auth as auth_router


@pytest.fixture(autouse=True)
def _forget_failed_logins():
    auth_router._failed_logins.clear()
    yield
    auth_router._failed_logins.clear()


def _login(client, password="testpassword", username="admin_test"):
    return client.post("/api/auth/login", json={"username": username, "password": password})


def _bearer(response):
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def test_only_built_files_are_served(tmp_path):
    dist = (tmp_path / "dist").resolve()
    dist.mkdir()
    (dist / "index.html").write_text("index")
    (dist / "logo.png").write_text("logo")
    secret = tmp_path / ".env"
    secret.write_text("secret")
    (dist / "link").symlink_to(secret)

    assert find_frontend_file("logo.png", dist) == dist / "logo.png"
    for path in ["../.env", "/etc/passwd", str(secret), "a/../../.env", "link", "timetable", "", "\0"]:
        assert find_frontend_file(path, dist) == dist / "index.html", path


def test_unknown_api_path_is_404(client):
    assert client.get("/api/nope").status_code == 404


@pytest.mark.parametrize(
    "public", ["", "dev-secret-key-change-in-production", "changeme-generate-a-real-secret"]
)
def test_published_signing_keys_are_never_used(public):
    settings = Settings(jwt_secret_key=public)
    assert settings.jwt_secret_key != public
    assert len(settings.jwt_secret_key) > 40


def test_missing_token_is_401(client):
    assert client.get("/api/batches").status_code == 401
    assert client.post("/api/batches", json={"name": "X"}).status_code == 401


def test_changing_the_password_signs_out_other_sessions(client, admin_user):
    old = _bearer(_login(client))
    wrong = client.post(
        "/api/auth/change-password", headers=old,
        json={"current_password": "nope", "new_password": "a-better-password"},
    )
    assert wrong.status_code == 400
    changed = client.post(
        "/api/auth/change-password", headers=old,
        json={"current_password": "testpassword", "new_password": "a-better-password"},
    )
    assert changed.status_code == 200
    assert client.get("/api/auth/me", headers=old).status_code == 401
    assert client.get("/api/auth/me", headers=_bearer(changed)).status_code == 200
    assert _login(client).status_code == 401
    assert _login(client, "a-better-password").status_code == 200


def test_repeated_wrong_passwords_are_slowed_down(client, admin_user):
    for _ in range(auth_router.MAX_FAILED_LOGINS):
        assert _login(client, "wrong").status_code == 401
    assert _login(client).status_code == 429


def test_faculty_accounts_can_read_but_not_change(client, db_session):
    db_session.add(User(
        username="teacher", hashed_password=get_password_hash("testpassword"),
        role=UserRole.faculty, is_active=True,
    ))
    db_session.commit()
    headers = _bearer(_login(client, username="teacher"))
    assert client.get("/api/batches", headers=headers).status_code == 200
    assert client.post("/api/batches", headers=headers, json={"name": "X"}).status_code == 403
