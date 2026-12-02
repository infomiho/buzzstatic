import hashlib
import io
import zipfile
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from server.site_tags import InvalidTags, normalize_tags


def _session_token(database, *, github_id: int = 1, login: str = "owner") -> str:
    raw = f"buzz_sess_{login}"
    with database.connect() as conn:
        cursor = conn.execute(
            "INSERT INTO users (github_id, github_login) VALUES (?, ?)",
            (github_id, login),
        )
        conn.execute(
            "INSERT INTO sessions (id, user_id, expires_at) VALUES (?, ?, ?)",
            (
                hashlib.sha256(raw.encode()).hexdigest(),
                cursor.lastrowid,
                (datetime.now() + timedelta(days=1)).isoformat(),
            ),
        )
    return raw


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _archive() -> bytes:
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        archive.writestr("index.html", "home")
    return output.getvalue()


def _deploy(client: TestClient, token: str, site: str = "docs") -> None:
    response = client.post(
        "/deploy",
        headers={**_auth(token), "x-buzz-site": site},
        files={"file": ("site.zip", _archive(), "application/zip")},
    )
    assert response.status_code == 200


def _put_tags(client: TestClient, token: str, tags: list[str], site: str = "docs"):
    return client.put(f"/sites/{site}/tags", headers=_auth(token), json={"tags": tags})


def _listed_tags(client: TestClient, token: str) -> dict[str, list[str]]:
    return {site["name"]: site["tags"] for site in client.get("/sites", headers=_auth(token)).json()}


@pytest.fixture
def owner(database):
    return _session_token(database)


@pytest.fixture
def client(make_app, owner):
    client = TestClient(make_app())
    _deploy(client, owner)
    return client


def test_normalize_tags_lowercases_strips_hash_dedupes_and_sorts():
    assert normalize_tags([" #Docs", "client", "docs", "CLIENT"]) == ["client", "docs"]


@pytest.mark.parametrize("tag", ["", "my tag", "-docs", "dócs", "a" * 33, "docs!"])
def test_normalize_tags_rejects_invalid_tags(tag):
    with pytest.raises(InvalidTags):
        normalize_tags([tag])


def test_normalize_tags_limits_tags_per_site():
    with pytest.raises(InvalidTags, match="up to 10 tags"):
        normalize_tags([f"tag-{number}" for number in range(11)])


def test_replacing_tags_returns_and_lists_the_normalized_set(client, owner):
    response = _put_tags(client, owner, ["#Docs", "client", "docs"])

    assert response.status_code == 200
    assert response.json() == {"tags": ["client", "docs"]}
    assert _listed_tags(client, owner) == {"docs": ["client", "docs"]}


def test_replacing_tags_drops_tags_left_out(client, owner):
    _put_tags(client, owner, ["client", "docs"])

    _put_tags(client, owner, ["docs"])

    assert _listed_tags(client, owner) == {"docs": ["docs"]}


def test_an_empty_list_clears_tags(client, owner):
    _put_tags(client, owner, ["docs"])

    response = _put_tags(client, owner, [])

    assert response.json() == {"tags": []}
    assert _listed_tags(client, owner) == {"docs": []}


def test_invalid_tags_are_rejected_without_changing_the_site(client, owner):
    _put_tags(client, owner, ["docs"])

    response = _put_tags(client, owner, ["client", "not valid"])

    assert response.status_code == 400
    assert "not valid" in response.json()["detail"]
    assert _listed_tags(client, owner) == {"docs": ["docs"]}


def test_tags_survive_redeploys(client, owner):
    _put_tags(client, owner, ["docs"])

    _deploy(client, owner)

    assert _listed_tags(client, owner) == {"docs": ["docs"]}


def test_deleting_a_site_deletes_its_tags(client, owner):
    _put_tags(client, owner, ["docs"])

    assert client.delete("/sites/docs", headers=_auth(owner)).status_code == 204
    _deploy(client, owner)

    assert _listed_tags(client, owner) == {"docs": []}


def test_only_the_owner_can_change_tags(client, database):
    stranger = _session_token(database, github_id=2, login="stranger")

    response = _put_tags(client, stranger, ["docs"])

    assert response.status_code == 403


def test_tagging_a_missing_site_is_not_found(client, owner):
    response = _put_tags(client, owner, ["docs"], site="missing")

    assert response.status_code == 404


def test_deployment_tokens_cannot_change_tags(client, database):
    deploy_token = "buzz_deploy_docs"
    with database.connect() as conn:
        conn.execute(
            "INSERT INTO deployment_tokens (id, name, site_name, user_id) VALUES (?, ?, ?, 1)",
            (hashlib.sha256(deploy_token.encode()).hexdigest(), "CI", "docs"),
        )

    response = _put_tags(client, deploy_token, ["docs"])

    assert response.status_code == 403
