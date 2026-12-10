from app.auth import open_to_network_without_key
from app.config import get_settings
from tests.conftest import upload_check


def test_no_key_means_open(client):
    assert client.get("/health").json()["auth_required"] is False
    assert client.get("/v1/checks").status_code == 200


def test_key_is_required_when_set(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "api_key", "secret-key")
    assert client.get("/health").json()["auth_required"] is True
    assert client.get("/health").status_code == 200  # health stays open
    assert client.get("/ui/").status_code == 200  # the page itself stays open
    for path in ("/v1/checks", "/v1/training/samples", "/v1/training/runs", "/v1/models"):
        assert client.get(path).status_code == 401, path
        assert client.get(path, headers={"X-API-Key": "wrong"}).status_code == 401, path
        assert client.get(path, headers={"X-API-Key": "secret-key"}).status_code == 200, path
    assert upload_check(client).status_code == 401


def test_refuses_network_without_key():
    assert open_to_network_without_key("0.0.0.0", "", False) is True
    assert open_to_network_without_key("0.0.0.0", "k", False) is False
    assert open_to_network_without_key("0.0.0.0", "", True) is False
    assert open_to_network_without_key("127.0.0.1", "", False) is False


def test_key_is_generated_once_for_network_host(tmp_path):
    from app.auth import ensure_api_key
    from app.config import Settings

    s = Settings(host="0.0.0.0", api_key="", allow_open_access=False, storage_dir=tmp_path)
    key = ensure_api_key(s)
    assert key and s.api_key == key and len(key) == 48
    assert (tmp_path / "api_key.txt").read_text().strip() == key

    again = Settings(host="0.0.0.0", api_key="", allow_open_access=False, storage_dir=tmp_path)
    assert ensure_api_key(again) == key  # same key after a restart

    assert ensure_api_key(Settings(host="127.0.0.1", api_key="", storage_dir=tmp_path)) is None
    own = Settings(host="0.0.0.0", api_key="mine", storage_dir=tmp_path)
    assert ensure_api_key(own) is None and own.api_key == "mine"
    assert ensure_api_key(Settings(host="0.0.0.0", api_key="", allow_open_access=True, storage_dir=tmp_path)) is None
