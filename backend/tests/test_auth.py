API = "/api/v1/auth"


def test_signup_creates_user_and_normalizes_input(client):
    response = client.post(f"{API}/signup", json={
        "full_name": "  Ali Khan ", "email": "ALI@Example.com", "username": "Ali_K", "password": "Password123"
    })
    assert response.status_code == 201
    body = response.json()
    assert body["email"] == "ali@example.com"
    assert body["username"] == "ali_k"
    assert body["full_name"] == "Ali Khan"
    assert "password" not in body and "password_hash" not in body


def test_signup_rejects_duplicates_and_bad_input(client):
    base = {"full_name": "Ali Khan", "email": "ali@example.com", "username": "ali_k", "password": "Password123"}
    assert client.post(f"{API}/signup", json=base).status_code == 201

    assert client.post(f"{API}/signup", json={**base, "username": "other_1"}).status_code == 409
    assert client.post(f"{API}/signup", json={**base, "email": "other@example.com"}).status_code == 409
    assert client.post(f"{API}/signup", json={**base, "email": "x@example.com", "username": "x", "password": "Password123"}).status_code == 422
    assert client.post(f"{API}/signup", json={**base, "email": "y@example.com", "username": "yy_1", "password": "short"}).status_code == 422
    assert client.post(f"{API}/signup", json={**base, "email": "not-an-email"}).status_code == 422


def test_login_sets_httponly_cookie_and_me_works(client, signup_and_login):
    signup_and_login(client)
    # the cookie was set by the login call inside the fixture
    assert client.get(f"{API}/me").json()["email"] == "ali@example.com"

    login = client.post(f"{API}/login", json={"email": "ali@example.com", "password": "Password123"})
    cookie = login.headers["set-cookie"].lower()
    assert "access_token=" in cookie
    assert "httponly" in cookie
    assert "samesite=lax" in cookie
    assert "path=/" in cookie
    assert "access_token" not in login.text  # the token is never in the JSON body


def test_remember_me_makes_the_cookie_last_longer(client, signup_and_login):
    signup_and_login(client)
    short = client.post(f"{API}/login", json={"email": "ali@example.com", "password": "Password123"})
    long = client.post(f"{API}/login", json={"email": "ali@example.com", "password": "Password123", "remember": True})
    assert "max-age=1800" in short.headers["set-cookie"].lower()
    assert "max-age=604800" in long.headers["set-cookie"].lower()


def test_wrong_credentials_are_rejected_without_hints(client, make_client, signup_and_login):
    signup_and_login(client)
    other = make_client()
    wrong_pw = other.post(f"{API}/login", json={"email": "ali@example.com", "password": "nope-nope"})
    unknown = other.post(f"{API}/login", json={"email": "nobody@example.com", "password": "nope-nope"})
    assert wrong_pw.status_code == unknown.status_code == 401
    assert wrong_pw.json() == unknown.json()


def test_protected_routes_reject_missing_or_forged_cookie(make_client):
    anonymous = make_client()
    assert anonymous.get(f"{API}/me").status_code == 401
    assert anonymous.get("/api/v1/companies/").status_code == 401

    anonymous.cookies.set("access_token", "not-a-real-token")
    assert anonymous.get(f"{API}/me").status_code == 401


def test_logout_clears_the_session(client, signup_and_login):
    signup_and_login(client)
    assert client.get(f"{API}/me").status_code == 200
    assert client.post(f"{API}/logout").status_code == 200
    assert client.get(f"{API}/me").status_code == 401


def test_update_profile_and_username_conflict(make_client, signup_and_login):
    first, second = make_client(), make_client()
    signup_and_login(first, "ali@example.com", "ali_k")
    signup_and_login(second, "sara@example.com", "sara_n", name="Sara Noor")

    updated = first.patch(f"{API}/me", json={"full_name": "Ali Raza Khan", "username": "ali_raza"})
    assert updated.status_code == 200
    assert updated.json()["full_name"] == "Ali Raza Khan" and updated.json()["username"] == "ali_raza"

    assert first.patch(f"{API}/me", json={"username": "sara_n"}).status_code == 409
    assert first.patch(f"{API}/me", json={"username": "x"}).status_code == 422


def test_change_password(client, signup_and_login):
    signup_and_login(client)
    assert client.post(f"{API}/change-password", json={"current_password": "wrong-one", "new_password": "NewPassword456"}).status_code == 400
    assert client.post(f"{API}/change-password", json={"current_password": "Password123", "new_password": "Password123"}).status_code == 400
    assert client.post(f"{API}/change-password", json={"current_password": "Password123", "new_password": "short"}).status_code == 422
    assert client.post(f"{API}/change-password", json={"current_password": "Password123", "new_password": "NewPassword456"}).status_code == 200

    assert client.post(f"{API}/login", json={"email": "ali@example.com", "password": "Password123"}).status_code == 401
    assert client.post(f"{API}/login", json={"email": "ali@example.com", "password": "NewPassword456"}).status_code == 200


def test_cors_allows_only_the_configured_frontend(client):
    allowed = client.options("/api/v1/auth/login", headers={
        "Origin": "http://localhost:8080", "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "content-type"})
    assert allowed.headers.get("access-control-allow-origin") == "http://localhost:8080"
    assert allowed.headers.get("access-control-allow-credentials") == "true"

    blocked = client.options("/api/v1/auth/login", headers={
        "Origin": "http://evil.example", "Access-Control-Request-Method": "POST"})
    assert "access-control-allow-origin" not in blocked.headers
