"""Sign-in and permissions through the real API: contract editors and matter membership."""

import pytest
from fastapi.testclient import TestClient

from app.core.auth import AuthError, Principal
from app.core.embeddings import HashingEmbeddings
from app.core.llm import FakeLLM
from app.main import create_app
from tests.conftest import TEST_DIM, data_file, make_settings

pytestmark = pytest.mark.db

USERS = {
    "t-editor": Principal("s1", "erin@corvane.test", frozenset({"contract-editors"})),
    "t-alice": Principal("s2", "alice@corvane.test"),
    "t-bob": Principal("s3", "bob@corvane.test"),
}


class FakeVerifier:
    """Maps opaque test tokens to users; anything else is rejected like a bad signature."""

    def verify(self, token: str) -> Principal:
        if token not in USERS:
            raise AuthError("bad signature")
        return USERS[token]


def as_(name: str) -> dict:
    return {"Authorization": f"Bearer t-{name}"}


@pytest.fixture
def client(store, database_url):
    app = create_app(
        make_settings(database_url),
        llm=FakeLLM(),
        embeddings=HashingEmbeddings(TEST_DIM),
        auth=FakeVerifier(),
    )
    with TestClient(app) as c:
        yield c


def _upload(client, who: str):
    p = data_file("contracts/NDA-IRONBRIDGE-001.md")
    return client.post(
        "/documents", files={"file": (p.name, p.read_bytes(), "text/markdown")}, headers=as_(who)
    )


# ---------------------------------------------------------------------- sign-in
def test_every_route_needs_a_token_except_health(client):
    assert client.get("/health").status_code == 200
    for path in ("/documents", "/me", "/eval/runs", "/matters"):
        r = client.get(path)
        assert r.status_code == 401 and r.headers["www-authenticate"] == "Bearer"
    assert client.post("/ask", json={"question": "What is the term?"}).status_code == 401


def test_a_bad_token_is_rejected(client):
    r = client.get("/documents", headers={"Authorization": "Bearer forged"})
    assert r.status_code == 401


def test_me_tells_the_ui_what_to_offer(client):
    assert client.get("/me", headers=as_("editor")).json()["is_editor"] is True
    me = client.get("/me", headers=as_("alice")).json()
    assert me == {
        "email": "alice@corvane.test",
        "is_editor": False,
        "groups": [],
        "auth_mode": "off",
    }


# ---------------------------------------------------------------------- contract editors
def test_only_editors_can_change_the_library(client):
    assert _upload(client, "alice").status_code == 403
    assert _upload(client, "editor").status_code == 201
    # Everyone signed in can read it.
    assert [c["contract_id"] for c in client.get("/documents", headers=as_("alice")).json()] == [
        "NDA-IRONBRIDGE-001"
    ]
    assert client.get("/documents/NDA-IRONBRIDGE-001/file", headers=as_("bob")).status_code == 200
    assert client.delete("/documents/NDA-IRONBRIDGE-001", headers=as_("bob")).status_code == 403
    assert client.delete("/documents/NDA-IRONBRIDGE-001", headers=as_("editor")).status_code == 200


def test_only_editors_can_start_a_paid_eval(client):
    r = client.post("/eval/run", json={"kind": "retrieval"}, headers=as_("alice"))
    assert r.status_code == 403


# ---------------------------------------------------------------------- matter membership
def test_the_first_person_on_a_matter_owns_it_and_others_are_kept_out(client):
    r = client.post("/sessions", json={"matter_id": "northwind-renewal"}, headers=as_("alice"))
    assert r.status_code == 201
    alice_session = r.json()["session_id"]
    members = client.get("/matters/northwind-renewal/members", headers=as_("alice")).json()
    assert members["members"][0]["email"] == "alice@corvane.test"
    assert members["members"][0]["role"] == "owner"

    # Bob is not a member: every way in is closed.
    assert (
        client.post(
            "/sessions", json={"matter_id": "northwind-renewal"}, headers=as_("bob")
        ).status_code
        == 403
    )
    assert client.get(f"/sessions/{alice_session}", headers=as_("bob")).status_code == 403
    assert client.get("/matters/northwind-renewal/memory", headers=as_("bob")).status_code == 403
    r = client.post(
        "/chat",
        json={"question": "What is the cap?", "session_id": alice_session},
        headers=as_("bob"),
    )
    assert r.status_code == 403  # can't ride on someone else's session either
    # Even a contract editor isn't a matter member by default.
    assert client.get("/matters/northwind-renewal/memory", headers=as_("editor")).status_code == 403


def test_the_owner_adds_and_removes_members(client):
    client.post("/sessions", json={"matter_id": "m1"}, headers=as_("alice"))
    r = client.post("/matters/m1/members", json={"email": "Bob@Corvane.test"}, headers=as_("alice"))
    assert r.status_code == 201  # stored lower-cased
    assert client.post("/sessions", json={"matter_id": "m1"}, headers=as_("bob")).status_code == 201
    assert [
        m["matter_id"] for m in client.get("/matters", headers=as_("bob")).json()["matters"]
    ] == ["m1"]

    # Members can't manage membership; only the owner can.
    r = client.post("/matters/m1/members", json={"email": "erin@corvane.test"}, headers=as_("bob"))
    assert r.status_code == 403
    # The owner can't be removed; members can.
    assert (
        client.delete("/matters/m1/members/alice@corvane.test", headers=as_("alice")).status_code
        == 404
    )
    assert (
        client.delete("/matters/m1/members/bob@corvane.test", headers=as_("alice")).status_code
        == 200
    )
    assert client.post("/sessions", json={"matter_id": "m1"}, headers=as_("bob")).status_code == 403


def test_a_member_can_chat_on_the_matter(client):
    client.post("/sessions", json={"matter_id": "m2"}, headers=as_("alice"))
    client.post("/matters/m2/members", json={"email": "bob@corvane.test"}, headers=as_("alice"))
    r = client.post(
        "/chat", json={"question": "What is the term?", "matter_id": "m2"}, headers=as_("bob")
    )
    assert r.status_code == 200 and "event: done" in r.text
