API = "/api/v1/companies/"


def test_company_crud(client, signup_and_login):
    signup_and_login(client)

    created = client.post(API, json={"name": "  Acme Traders "})
    assert created.status_code == 201
    company = created.json()
    assert company["name"] == "Acme Traders"

    assert [c["id"] for c in client.get(API).json()] == [company["id"]]
    assert client.get(f"{API}{company['id']}").json()["name"] == "Acme Traders"

    renamed = client.put(f"{API}{company['id']}", json={"name": "Acme Ltd"})
    assert renamed.status_code == 200 and renamed.json()["name"] == "Acme Ltd"

    assert client.delete(f"{API}{company['id']}").status_code == 200
    assert client.get(API).json() == []
    assert client.get(f"{API}{company['id']}").status_code == 404


def test_company_name_validation(client, signup_and_login):
    signup_and_login(client)
    assert client.post(API, json={"name": "a"}).status_code == 422
    assert client.post(API, json={"name": "   "}).status_code == 422  # spaces only must not be saved
    assert client.post(API, json={}).status_code == 422
    assert client.post(API, json={"name": "x" * 151}).status_code == 422


def test_users_cannot_touch_each_others_companies(make_client, signup_and_login):
    owner, intruder = make_client(), make_client()
    signup_and_login(owner, "owner@example.com")
    signup_and_login(intruder, "intruder@example.com", name="Intruder One")

    company = owner.post(API, json={"name": "Private Co"}).json()
    url = f"{API}{company['id']}"

    assert intruder.get(API).json() == []
    assert intruder.get(url).status_code == 404
    assert intruder.put(url, json={"name": "Hacked"}).status_code == 404
    assert intruder.delete(url).status_code == 404
    assert owner.get(url).json()["name"] == "Private Co"


def test_company_routes_need_login(make_client):
    anonymous = make_client()
    assert anonymous.get(API).status_code == 401
    assert anonymous.post(API, json={"name": "Acme"}).status_code == 401
