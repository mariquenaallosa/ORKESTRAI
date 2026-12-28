import asyncio
import os

import pytest
import yaml
from httpx2 import ASGITransport, AsyncClient

from app import clients, main

SECOND_CLIENT = {
    "id": "test-label",
    "name": "Test Label",
    "activity": ["Record label"],
    "colors": {
        "background": "#101010",
        "surface": "#202020",
        "primary": "#FF8800",
        "accent": "#00AA88",
        "text": "#FAFAFA",
        "muted": "#A0A0A0",
    },
    "slogans": ["Test slogan."],
    "forbidden_slogans": ["Bad slogan"],
    "brand": "# Test Label\n\nA test client.\n",
}


def call(method, path, **kwargs):
    async def request():
        async with AsyncClient(
            transport=ASGITransport(app=main.app), base_url="http://testserver"
        ) as http:
            return await http.request(method, path, **kwargs)

    return asyncio.run(request())


def upload(client_id, kind, name, content=b"data"):
    return call(
        "POST",
        f"/clients/{client_id}/assets/{kind}",
        files={"file": (name, content, "application/octet-stream")},
    )


def test_lists_aldisco_as_the_first_client():
    response = call("GET", "/clients")

    assert response.status_code == 200
    body = response.json()
    assert [client["id"] for client in body["clients"]] == ["aldisco"]
    assert body["issues"] == []


def test_aldisco_profile_follows_the_master_plan():
    response = call("GET", "/clients/aldisco")

    assert response.status_code == 200
    aldisco = response.json()
    assert aldisco["name"] == "Aldisco"
    assert aldisco["slogans"] == [
        "Lo viejo sí funciona.",
        "Cultura vinilo. Cultura Aldisco.",
    ]
    assert "Más música. Menos ruido" in aldisco["forbidden_slogans"]
    assert "No inventar fechas ni artistas." in aldisco["restrictions"]
    assert aldisco["brand"].startswith("# Aldisco")


def test_creates_reads_and_updates_a_client(clients_dir):
    created = call("POST", "/clients", json=SECOND_CLIENT)

    assert created.status_code == 201
    assert created.json()["id"] == "test-label"
    saved = yaml.safe_load((clients_dir / "test-label" / "client.yaml").read_text())
    assert saved["name"] == "Test Label"
    assert "brand" not in saved
    assert (clients_dir / "test-label" / "brand.md").read_text() == SECOND_CLIENT[
        "brand"
    ]
    assert [c["id"] for c in call("GET", "/clients").json()["clients"]] == [
        "aldisco",
        "test-label",
    ]

    changed = {**SECOND_CLIENT, "name": "Renamed Label", "brand": "# New\n"}
    updated = call("PUT", "/clients/test-label", json=changed)

    assert updated.status_code == 200
    assert call("GET", "/clients/test-label").json()["name"] == "Renamed Label"
    assert (clients_dir / "test-label" / "brand.md").read_text() == "# New\n"


def test_create_refuses_an_existing_client():
    response = call("POST", "/clients", json={**SECOND_CLIENT, "id": "aldisco"})

    assert response.status_code == 409
    assert response.json()["detail"] == "Client already exists."
    assert call("GET", "/clients/aldisco").json()["name"] == "Aldisco"


def test_update_requires_an_existing_client_with_the_same_id():
    missing = call("PUT", "/clients/test-label", json=SECOND_CLIENT)
    mismatch = call("PUT", "/clients/aldisco", json=SECOND_CLIENT)

    assert missing.status_code == 404
    assert mismatch.status_code == 422
    assert mismatch.json()["detail"] == "The client id cannot change."


@pytest.mark.parametrize(
    "change",
    [
        {"id": "../escape"},
        {"id": "Upper"},
        {"id": ""},
        {"colors": {**SECOND_CLIENT["colors"], "text": "red"}},
        {"slogans": []},
        {"slogans": ["Bad slogan!"]},
        {"unknown": "field"},
    ],
)
def test_client_profiles_are_validated(change, clients_dir):
    response = call("POST", "/clients", json={**SECOND_CLIENT, **change})

    assert response.status_code == 422
    assert sorted(path.name for path in clients_dir.iterdir()) == ["aldisco"]


@pytest.mark.parametrize("client_id", ["..", "Aldisco", "a" * 41, "al%2Fdisco"])
def test_unknown_or_unsafe_client_ids_are_not_found(client_id):
    assert call("GET", f"/clients/{client_id}").status_code in (404, 422)
    assert call("GET", f"/clients/{client_id}/assets").status_code in (404, 422)


def test_a_symlinked_client_folder_is_refused(clients_dir, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (clients_dir / "linked").symlink_to(outside, target_is_directory=True)

    assert call("GET", "/clients/linked").status_code == 404
    assert upload("linked", "logos", "logo.png").status_code == 404
    assert list(outside.iterdir()) == []


def test_an_invalid_client_file_is_reported_not_served(clients_dir):
    (clients_dir / "broken").mkdir()
    (clients_dir / "broken" / "client.yaml").write_text("id: broken\nname: [\n")

    body = call("GET", "/clients").json()

    assert [client["id"] for client in body["clients"]] == ["aldisco"]
    assert body["issues"] == [
        {"client": "broken", "message": "client.yaml: could not read the profile."}
    ]
    assert call("GET", "/clients/broken").status_code == 404


def test_uploads_and_lists_assets(clients_dir):
    response = upload("aldisco", "photos", "Session_01.JPG", b"jpeg-bytes")

    assert response.status_code == 201
    assert response.json() == {"kind": "photos", "name": "Session_01.JPG", "size": 10}
    path = clients_dir / "aldisco" / "assets" / "photos" / "Session_01.JPG"
    assert path.read_bytes() == b"jpeg-bytes"
    assert call("GET", "/clients/aldisco/assets").json() == [
        {"kind": "photos", "name": "Session_01.JPG", "size": 10}
    ]


def test_uploads_never_overwrite_an_asset(clients_dir):
    assert upload("aldisco", "logos", "logo.png", b"original").status_code == 201

    response = upload("aldisco", "logos", "logo.png", b"replacement")

    assert response.status_code == 409
    assert response.json()["detail"] == "An asset with that name already exists."
    path = clients_dir / "aldisco" / "assets" / "logos" / "logo.png"
    assert path.read_bytes() == b"original"


@pytest.mark.parametrize(
    ("kind", "name", "status"),
    [
        ("scripts", "logo.png", 404),
        ("logos", "run.sh", 422),
        ("logos", "../logo.png", 422),
        ("logos", ".hidden.png", 422),
        ("fonts", "font.png", 422),
    ],
)
def test_uploads_check_kind_name_and_extension(kind, name, status, clients_dir):
    response = upload("aldisco", kind, name)

    assert response.status_code == status
    assert not (clients_dir / "aldisco" / "assets").exists()
    assert not (clients_dir / "logo.png").exists()


def test_uploads_over_the_size_limit_leave_no_file(clients_dir, monkeypatch):
    monkeypatch.setattr(clients, "MAX_ASSET_BYTES", 8)

    response = upload("aldisco", "audio", "jingle.mp3", b"123456789")

    assert response.status_code == 413
    assert not (clients_dir / "aldisco" / "assets" / "audio" / "jingle.mp3").exists()


def test_an_asset_folder_cannot_be_a_symlink(clients_dir, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (clients_dir / "aldisco" / "assets").mkdir()
    os.symlink(outside, clients_dir / "aldisco" / "assets" / "logos")

    response = upload("aldisco", "logos", "logo.png")

    assert response.status_code == 422
    assert list(outside.iterdir()) == []


def test_clients_do_not_see_each_others_assets(clients_dir):
    assert call("POST", "/clients", json=SECOND_CLIENT).status_code == 201
    assert upload("aldisco", "logos", "aldisco.png").status_code == 201

    assert call("GET", "/clients/test-label/assets").json() == []
    assert len(call("GET", "/clients/aldisco/assets").json()) == 1


def test_saving_a_profile_never_follows_a_leftover_temporary_symlink(
    clients_dir, tmp_path
):
    outside = tmp_path / "secret.txt"
    outside.write_text("secret")
    (clients_dir / "aldisco" / ".brand.md.tmp").symlink_to(outside)
    aldisco = call("GET", "/clients/aldisco").json()

    response = call("PUT", "/clients/aldisco", json={**aldisco, "brand": "# New\n"})

    assert response.status_code == 200
    assert outside.read_text() == "secret"
    assert (clients_dir / "aldisco" / "brand.md").read_text() == "# New\n"
