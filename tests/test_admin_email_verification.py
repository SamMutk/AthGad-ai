from types import SimpleNamespace

import app as app_module


class _UpdateResult:
    rowcount = 1


class _Connection:
    def __init__(self, user=None):
        self.statements = []
        self.user = user

    def execute(self, statement, params):
        self.statements.append((str(statement), params))
        if str(statement).lstrip().upper().startswith("SELECT"):
            return _SelectResult(self.user)
        return _UpdateResult()


class _SelectResult:
    def __init__(self, user):
        self.user = user

    def fetchone(self):
        return self.user


class _Transaction:
    def __init__(self, connection):
        self.connection = connection

    def __enter__(self):
        return self.connection

    def __exit__(self, exc_type, exc_value, traceback):
        return False


class _Engine:
    def __init__(self, user=None):
        self.connection = _Connection(user)

    def connect(self):
        return _Transaction(self.connection)

    def begin(self):
        return _Transaction(self.connection)


def _client():
    app_module.app.config.update(TESTING=True, WTF_CSRF_ENABLED=False)
    return app_module.app.test_client()


def test_admin_email_is_promoted_after_signed_link_confirmation(monkeypatch):
    email = "admin@example.com"
    monkeypatch.setattr(app_module.Config, "ADMIN_EMAIL", email)
    engine = _Engine()
    monkeypatch.setattr(app_module, "get_db_engine", lambda: engine)
    token = app_module.admin_email_verification_serializer.dumps(
        email, salt="admin-email-verification")

    client = _client()
    response = client.get(f"/verify-admin-email/{token}")

    assert response.status_code == 200
    assert engine.connection.statements == []

    response = client.post(f"/verify-admin-email/{token}")

    assert response.status_code == 302
    statement, params = engine.connection.statements[0]
    assert "admin_email_verified = TRUE" in statement
    assert "role = 'admin'" in statement
    assert params == {"email": email}


def test_invalid_admin_email_token_cannot_promote_account(monkeypatch):
    monkeypatch.setattr(app_module.Config, "ADMIN_EMAIL", "admin@example.com")
    client = _client()

    response = client.post("/verify-admin-email/not-a-valid-token")

    assert response.status_code == 302
    assert response.headers["Location"].endswith("/login")


def test_verified_admin_email_is_promoted_on_password_login(monkeypatch):
    email = "admin@example.com"
    user = SimpleNamespace(
        full_name="Admin",
        email=email,
        password_hash="hashed",
        role="citizen",
        admin_email_verified=True,
    )
    engine = _Engine(user)
    monkeypatch.setattr(app_module.Config, "ADMIN_EMAIL", email)
    monkeypatch.setattr(app_module, "get_db_engine", lambda: engine)
    monkeypatch.setattr(app_module, "check_password_hash", lambda stored, supplied: True)

    response = _client().post(
        "/login", data={"email": email, "password": "valid-password"})

    assert response.status_code == 302
    assert response.headers["Location"].endswith("/admin")
    assert any("UPDATE users SET role = 'admin'" in sql for sql, _ in engine.connection.statements)


def test_unverified_admin_email_login_requests_verification_without_session(monkeypatch):
    email = "admin@example.com"
    user = SimpleNamespace(
        full_name="Admin",
        email=email,
        password_hash="hashed",
        role="citizen",
        admin_email_verified=False,
    )
    engine = _Engine(user)
    sent = []
    monkeypatch.setattr(app_module.Config, "ADMIN_EMAIL", email)
    monkeypatch.setattr(app_module, "get_db_engine", lambda: engine)
    monkeypatch.setattr(app_module, "check_password_hash", lambda stored, supplied: True)
    monkeypatch.setattr(
        app_module.alert_service,
        "send_admin_verification_email",
        lambda recipient, url: sent.append((recipient, url)) or True,
    )
    client = _client()

    response = client.post(
        "/login", data={"email": email, "password": "valid-password"})

    assert response.status_code == 302
    assert response.headers["Location"].endswith("/login")
    assert sent and sent[0][0] == email
    with client.session_transaction() as session:
        assert "user_email" not in session
