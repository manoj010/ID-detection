"""The admin UI is the home page; the API routes and /ui/ keep working."""


def test_home_page_is_the_ui(client):
    res = client.get("/")
    assert res.status_code == 200 and "text/html" in res.headers["content-type"] and "ID Verify" in res.text
    assert client.get("/styles.css").status_code == 200 and client.get("/app.js").status_code == 200


def test_api_and_old_ui_address_still_work(client):
    assert client.get("/health").status_code == 200
    assert client.get("/docs").status_code == 200
    assert client.get("/ui/").status_code == 200
    assert client.get("/v1/checks").status_code in (200, 401)
