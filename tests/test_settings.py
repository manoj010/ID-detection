"""Settings changed in the web UI."""

from app.config import get_settings
from tests.conftest import CLIENT


def items(client):
    return {i["key"]: i for i in client.get("/v1/settings", headers=CLIENT).json()["items"]}


def test_lists_settings_and_hides_the_key(client):
    got = items(client)
    assert got["docshield_base_url"]["value"] == "http://docshield.test"
    assert got["docshield_api_key"]["value"] == "" and got["docshield_api_key"]["is_set"] in (True, False)
    assert got["docshield_base_url"]["from_web"] is False


def test_change_applies_at_once_and_reset_restores_env(client):
    r = client.put("/v1/settings", headers=CLIENT, json={"values": {
        "docshield_base_url": "https://new.example.dev/", "docshield_timeout": "60", "docuguard_enabled": False}})
    assert r.status_code == 200 and "docshield_base_url" in r.json()["changed"]
    s = get_settings()
    assert s.docshield_base_url == "https://new.example.dev"   # trailing slash dropped
    assert s.docshield_timeout == 60.0 and s.docuguard_enabled is False
    assert items(client)["docshield_base_url"]["from_web"] is True

    client.delete("/v1/settings/docshield_base_url", headers=CLIENT)
    assert get_settings().docshield_base_url == "http://docshield.test"
    assert items(client)["docshield_base_url"]["from_web"] is False


def test_secret_is_kept_when_blank_and_never_returned(client):
    client.put("/v1/settings", headers=CLIENT, json={"values": {"docshield_api_key": "sk-secret"}})
    assert get_settings().docshield_api_key == "sk-secret"
    body = client.put("/v1/settings", headers=CLIENT, json={"values": {"docshield_api_key": "", "docshield_model": "m2"}}).json()
    assert get_settings().docshield_api_key == "sk-secret" and get_settings().docshield_model == "m2"
    assert "sk-secret" not in str(body)
    assert next(i for i in body["items"] if i["key"] == "docshield_api_key")["is_set"] is True


def test_validation_rejects_bad_values_and_saves_nothing(client):
    for values in ({"docshield_base_url": "ftp://x"}, {"docshield_temperature": "5"}, {"docshield_timeout": "abc"},
                   {"database_url": "mysql://x"}, {"face_match_threshold": "3"}):
        assert client.put("/v1/settings", headers=CLIENT, json={"values": values}).status_code == 422, values
    both = client.put("/v1/settings", headers=CLIENT, json={"values": {"docshield_model": "ok", "docshield_timeout": "x"}})
    assert both.status_code == 422 and get_settings().docshield_model != "ok"


def test_saved_settings_survive_a_restart(client):
    client.put("/v1/settings", headers=CLIENT, json={"values": {"docshield_model": "kept-model"}})
    get_settings().docshield_model = "reverted"            # what a fresh process starts with
    from app import db as db_module
    from app.services import app_settings
    with db_module.session_factory()() as db:
        app_settings.apply(db)
    assert get_settings().docshield_model == "kept-model"


def test_connection_test(client):
    assert client.post("/v1/settings/test-docshield", headers=CLIENT).json()["ok"] is True
