import datetime

from app.portfolio.models import Portfolio


def _register(client, email):
    r = client.post("/api/v1/auth/register", json={"email": email, "password": "test-pass-123"})
    assert r.status_code == 201, r.text


def test_portfolio_api_requires_login(api_client):
    assert api_client.get("/api/v1/portfolio/portfolios").status_code == 401


def test_each_user_sees_only_their_own_portfolios(api_client, db_session):
    _register(api_client, "one@example.test")
    assert api_client.get("/api/v1/auth/me").status_code == 200  # binds the shared session to user one
    mine = Portfolio(name="mine", market="US", base_currency="USD", start_date=datetime.date(2022, 8, 21),
                     initial_value=1000, mode="mock")
    db_session.add(mine)
    db_session.commit()
    url = f"/api/v1/portfolio/portfolios/{mine.id}"
    db_session.expunge_all()  # a real request starts with an empty session
    assert api_client.get(url).json()["name"] == "mine"

    _register(api_client, "two@example.test")
    db_session.expunge_all()
    assert api_client.get(url).status_code == 404
    assert api_client.delete(url).status_code == 404
    assert api_client.get("/api/v1/portfolio/portfolios").json() == {"portfolios": []}


def test_wrong_password_and_logout(api_client):
    _register(api_client, "three@example.test")
    bad = api_client.post("/api/v1/auth/login", json={"email": "three@example.test", "password": "nope-nope"})
    assert bad.status_code == 401
    api_client.post("/api/v1/auth/logout")
    assert api_client.get("/api/v1/auth/me").status_code == 401


def test_dealroom_workspace_api_requires_login(api_client):
    for path in ("/api/v1/deals", "/api/v1/companies", "/api/v1/documents/1"):
        assert api_client.get(path).status_code == 401, path
    assert api_client.get("/api/v1/health").status_code == 200  # liveness stays public for load balancers


def test_shared_workspace_is_limited_to_the_team(api_client, monkeypatch):
    from app.core.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "dealroom_team_emails", "Team@example.test")
    _register(api_client, "outsider@example.test")
    assert api_client.get("/api/v1/deals").status_code == 403
    assert api_client.get("/api/v1/auth/me").json()["dealroom"] is False
    assert api_client.get("/api/v1/portfolio/portfolios").status_code == 200  # Portfolio AI stays open to every account
    api_client.cookies.clear()
    _register(api_client, "team@example.test")
    assert api_client.get("/api/v1/deals").status_code == 200
    monkeypatch.setattr(settings, "dealroom_team_emails", "")
    monkeypatch.setattr(settings, "environment", "production")
    assert api_client.get("/api/v1/deals").status_code == 403  # no list in production: closed
