"""Focused tests for recent-chat pin, rename, share, and delete management."""

import uuid
from datetime import datetime, timedelta, timezone

from app.models.conversation import Conversation
from app.models.message import Message


API = "/api/v1/companies/"


def _create_user_company(client, signup_and_login, *, email, company_name="Acme"):
    signup_and_login(client, email=email)
    company = client.post(API, json={"name": company_name})
    assert company.status_code == 201, company.text
    return company.json()["id"]


def _create_conversation(client, company_id, title="New conversation"):
    response = client.post(
        f"{API}{company_id}/conversations",
        json={"title": title},
    )
    assert response.status_code == 201, response.text
    return response.json()


def _list_conversations(client, company_id):
    response = client.get(f"{API}{company_id}/conversations?limit=50")
    assert response.status_code == 200, response.text
    return response.json()


def test_pin_unpin_persists_ordering_without_touching_updated_at(
    client, signup_and_login, db_session
):
    company_id = _create_user_company(
        client, signup_and_login, email="pin@example.com"
    )
    first = _create_conversation(client, company_id, "First")
    second = _create_conversation(client, company_id, "Second")
    third = _create_conversation(client, company_id, "Third")

    base = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
    timestamps = {
        first["id"]: base,
        second["id"]: base + timedelta(minutes=5),
        third["id"]: base + timedelta(minutes=10),
    }
    for raw_id, timestamp in timestamps.items():
        conversation = db_session.get(Conversation, uuid.UUID(raw_id))
        conversation.updated_at = timestamp
    db_session.commit()

    assert [c["id"] for c in _list_conversations(client, company_id)] == [
        third["id"],
        second["id"],
        first["id"],
    ]
    original_updated_at = next(
        c["updated_at"]
        for c in _list_conversations(client, company_id)
        if c["id"] == first["id"]
    )

    pinned_first = client.patch(
        f"{API}{company_id}/conversations/{first['id']}",
        json={"pinned": True},
    )
    assert pinned_first.status_code == 200, pinned_first.text
    assert pinned_first.json()["pinned"] is True
    assert pinned_first.json()["updated_at"] == original_updated_at

    order = _list_conversations(client, company_id)
    assert [c["id"] for c in order] == [first["id"], third["id"], second["id"]]
    assert order[0]["pinned"] is True

    pinned_third = client.patch(
        f"{API}{company_id}/conversations/{third['id']}",
        json={"pinned": True},
    )
    assert pinned_third.status_code == 200, pinned_third.text
    assert [c["id"] for c in _list_conversations(client, company_id)] == [
        third["id"],
        first["id"],
        second["id"],
    ]

    unpinned_third = client.patch(
        f"{API}{company_id}/conversations/{third['id']}",
        json={"pinned": False},
    )
    assert unpinned_third.status_code == 200, unpinned_third.text
    assert [c["id"] for c in _list_conversations(client, company_id)] == [
        first["id"],
        third["id"],
        second["id"],
    ]

    unpinned_first = client.patch(
        f"{API}{company_id}/conversations/{first['id']}",
        json={"pinned": False},
    )
    assert unpinned_first.status_code == 200, unpinned_first.text
    assert [c["id"] for c in _list_conversations(client, company_id)] == [
        third["id"],
        second["id"],
        first["id"],
    ]


def test_rename_trims_validates_and_persists(client, signup_and_login):
    company_id = _create_user_company(
        client, signup_and_login, email="rename@example.com"
    )
    conversation = _create_conversation(client, company_id, "Original")
    url = f"{API}{company_id}/conversations/{conversation['id']}"

    renamed = client.patch(url, json={"title": "  Quarterly revenue  "})
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["title"] == "Quarterly revenue"
    assert _list_conversations(client, company_id)[0]["title"] == "Quarterly revenue"

    blank = client.patch(url, json={"title": "   "})
    assert blank.status_code == 422, blank.text

    explicit_null = client.patch(url, json={"title": None})
    assert explicit_null.status_code == 422, explicit_null.text

    too_long = client.patch(url, json={"title": "x" * 256})
    assert too_long.status_code == 422, too_long.text
    assert _list_conversations(client, company_id)[0]["title"] == "Quarterly revenue"


def test_conversation_actions_enforce_ownership_and_auth(
    make_client, signup_and_login
):
    owner = make_client()
    intruder = make_client()
    owner_company = _create_user_company(
        owner, signup_and_login, email="owner@example.com"
    )
    owner_conversation = _create_conversation(owner, owner_company, "Private")
    intruder_company = _create_user_company(
        intruder, signup_and_login, email="intruder@example.com"
    )

    owner_conv_url = f"{API}{owner_company}/conversations/{owner_conversation['id']}"
    intruder_own_company_url = (
        f"{API}{intruder_company}/conversations/{owner_conversation['id']}"
    )

    assert intruder.patch(owner_conv_url, json={"title": "Hacked"}).status_code == 404
    assert intruder.delete(owner_conv_url).status_code == 404
    assert intruder.post(f"{owner_conv_url}/share", json={}).status_code == 404
    assert intruder.patch(
        intruder_own_company_url, json={"pinned": True}
    ).status_code == 404
    assert intruder.delete(intruder_own_company_url).status_code == 404
    assert intruder.post(
        f"{intruder_own_company_url}/share", json={}
    ).status_code == 404

    assert owner.get(owner_conv_url).json()["title"] == "Private"
    assert owner.get(owner_conv_url).json()["pinned"] is False

    anonymous = make_client()
    assert anonymous.patch(owner_conv_url, json={"title": "Hacked"}).status_code == 401
    assert anonymous.delete(owner_conv_url).status_code == 401
    assert anonymous.post(f"{owner_conv_url}/share", json={}).status_code == 401


def test_share_link_is_read_only_safe_and_disappears_after_delete(
    client, make_client, signup_and_login, db_session
):
    company_id = _create_user_company(
        client, signup_and_login, email="share@example.com"
    )
    conversation = _create_conversation(client, company_id, "Shared planning")
    conversation_id = uuid.UUID(conversation["id"])

    # A share link has not been created yet.
    assert client.get("/api/v1/shared/conversations/not-a-real-token").status_code == 404

    shared = client.post(
        f"{API}{company_id}/conversations/{conversation['id']}/share",
        json={},
    )
    assert shared.status_code == 200, shared.text
    token = shared.json()["token"]
    assert isinstance(token, str) and len(token) >= 32

    # The token is idempotent for the owner and not leaked in list responses.
    shared_again = client.post(
        f"{API}{company_id}/conversations/{conversation['id']}/share",
        json={},
    )
    assert shared_again.status_code == 200
    assert shared_again.json()["token"] == token
    listed = _list_conversations(client, company_id)
    assert "share_token" not in listed[0]
    assert token not in str(listed)

    now = datetime.now(timezone.utc)
    db_session.add_all(
        [
            Message(
                conversation_id=conversation_id,
                role="system",
                content="private system prompt",
                metadata_json={"internal": "do-not-leak"},
                created_at=now,
            ),
            Message(
                conversation_id=conversation_id,
                role="user",
                content="Show revenue",
                metadata_json={"internal": "do-not-leak"},
                created_at=now + timedelta(seconds=1),
            ),
            Message(
                conversation_id=conversation_id,
                role="assistant",
                content="Revenue is ready for analysis.",
                metadata_json={
                    "generation_status": "completed",
                    "query_result": {"rows": [["secret-row"]]},
                },
                created_at=now + timedelta(seconds=2),
            ),
        ]
    )
    db_session.commit()

    # The public viewer needs no session cookie; a fresh anonymous client can read it.
    public = make_client()
    response = public.get(f"/api/v1/shared/conversations/{token}")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["title"] == "Shared planning"
    assert [m["role"] for m in body["messages"]] == ["user", "assistant"]
    assert [m["content"] for m in body["messages"]] == [
        "Show revenue",
        "Revenue is ready for analysis.",
    ]
    for message in body["messages"]:
        assert set(message.keys()) == {"id", "role", "content", "created_at"}
    serialized = str(body)
    assert "private system prompt" not in serialized
    assert "do-not-leak" not in serialized
    assert "secret-row" not in serialized

    deleted = client.delete(
        f"{API}{company_id}/conversations/{conversation['id']}"
    )
    assert deleted.status_code == 200, deleted.text
    assert _list_conversations(client, company_id) == []
    assert (
        client.get(
            f"{API}{company_id}/conversations/{conversation['id']}/messages"
        ).status_code
        == 404
    )
    assert client.get(f"/api/v1/shared/conversations/{token}").status_code == 404
    assert client.post(
        f"{API}{company_id}/conversations/{conversation['id']}/share",
        json={},
    ).status_code == 404
