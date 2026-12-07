from types import SimpleNamespace

import app as app_module


class _Result:
    rowcount = 1

    def __init__(self, row=None):
        self.row = row

    def fetchone(self):
        return self.row


class _Connection:
    def __init__(self):
        self.statements = []

    def execute(self, statement, params):
        sql = str(statement)
        self.statements.append((sql, params))
        if "SELECT user_code FROM users" in sql:
            return _Result(SimpleNamespace(user_code="USR-TEST"))
        if "SELECT review_id FROM site_reviews" in sql:
            return _Result(SimpleNamespace(review_id=7))
        return _Result()


class _Transaction:
    def __init__(self, connection):
        self.connection = connection

    def __enter__(self):
        return self.connection

    def __exit__(self, exc_type, exc_value, traceback):
        return False


class _Engine:
    def __init__(self):
        self.connection = _Connection()

    def begin(self):
        return _Transaction(self.connection)


class _ReadConnection:
    def __init__(self):
        self.statements = []

    def execute(self, statement, params=None):
        sql = str(statement)
        self.statements.append((sql, params))
        if "SELECT role FROM users" in sql:
            return _Result(SimpleNamespace(role="admin"))
        if "SELECT COUNT(*) AS total_reviews" in sql:
            return _Result(SimpleNamespace(
                total_reviews=0, average_rating=0, response_count=0))
        return _ReadResult()


class _ReadResult:
    def fetchone(self):
        return None

    def fetchall(self):
        return []


class _ReadEngine:
    def __init__(self):
        self.connection = _ReadConnection()

    def connect(self):
        return _Transaction(self.connection)

    def begin(self):
        return _Transaction(self.connection)


def _client():
    app_module.app.config.update(TESTING=True, WTF_CSRF_ENABLED=False)
    return app_module.app.test_client()


def test_review_page_requires_sign_in():
    response = _client().get("/reviews")

    assert response.status_code == 302
    assert response.headers["Location"].endswith("/login")


def test_landing_page_offers_review_sorting():
    response = _client().get("/?review_sort=highest")

    assert response.status_code == 200
    assert b'<option value="highest" selected>Highest rated</option>' in response.data


def test_invalid_rating_is_rejected_before_database_write():
    client = _client()
    with client.session_transaction() as user_session:
        user_session["user_email"] = "member@example.com"

    response = client.post("/reviews", data={"rating": "6", "comment": "Feedback"})

    assert response.status_code == 302
    assert response.headers["Location"].endswith("/reviews")


def test_member_can_edit_one_review_per_account(monkeypatch):
    engine = _Engine()
    monkeypatch.setattr(app_module, "get_db_engine", lambda: engine)
    client = _client()
    with client.session_transaction() as user_session:
        user_session["user_email"] = "member@example.com"

    response = client.post(
        "/reviews", data={"rating": "4", "comment": "A useful service."})

    assert response.status_code == 302
    upsert, params = engine.connection.statements[-1]
    assert "ON CONFLICT (user_code) DO UPDATE" in upsert
    assert "admin_response = NULL" in upsert
    assert params == {
        "user_code": "USR-TEST",
        "rating": 4,
        "comment": "A useful service.",
    }


def test_admin_review_response_requires_admin_sign_in():
    response = _client().post(
        "/admin/reviews/1/respond", data={"admin_response": "Thanks for your feedback."})

    assert response.status_code == 302
    assert response.headers["Location"].endswith("/login")


def test_member_and_admin_review_pages_render(monkeypatch):
    monkeypatch.setattr(app_module, "get_db_engine", _ReadEngine)
    client = _client()
    with client.session_transaction() as user_session:
        user_session["user_email"] = "member@example.com"
        user_session["user_role"] = "admin"
        user_session["user_name"] = "Site Admin"

    member_response = client.get("/reviews")
    admin_response = client.get("/admin/reviews")

    assert member_response.status_code == 200
    assert b"Rate your experience" in member_response.data
    assert admin_response.status_code == 200
    assert b"Rating distribution" in admin_response.data


def test_admin_can_save_a_response(monkeypatch):
    engine = _ReadEngine()
    monkeypatch.setattr(app_module, "get_db_engine", lambda: engine)
    client = _client()
    with client.session_transaction() as user_session:
        user_session["user_email"] = "admin@example.com"
        user_session["user_role"] = "admin"

    response = client.post(
        "/admin/reviews/17/respond",
        data={"admin_response": "Thanks for helping us improve."},
    )

    assert response.status_code == 302
    assert response.headers["Location"].endswith("/admin/reviews")
    sql, params = engine.connection.statements[-1]
    assert "UPDATE site_reviews" in sql
    assert params == {
        "response": "Thanks for helping us improve.",
        "email": "admin@example.com",
        "review_id": 17,
    }
