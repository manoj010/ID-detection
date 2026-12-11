"""The admin UI is the home page; the API routes and /ui/ keep working."""


def test_home_page_is_the_ui(client):
    res = client.get("/")
    assert res.status_code == 200 and "text/html" in res.headers["content-type"] and "ID Verify" in res.text
    assert 'id="dark-mode-toggle"' in res.text
    assert 'id="account-dark-mode-toggle"' in res.text
    assert 'id="menu-theme-toggle"' in res.text
    assert 'id="access-dialog"' in res.text
    assert 'id="key-dialog"' in res.text
    assert 'id="template-dialog"' in res.text
    assert 'id="tab-rules"' not in res.text
    css = client.get("/styles.css")
    js = client.get("/app.js")
    scan = client.get("/scan.js")
    assert css.status_code == 200 and ':root[data-theme="dark"]' in css.text and ".access-box" in css.text
    assert js.status_code == 200 and "id-verify-theme" in js.text and "faceStepFromCheck" in js.text and "mountDefaultRules" in js.text
    assert scan.status_code == 200 and "extract-face" in scan.text and "fly-face" in scan.text


def test_api_and_old_ui_address_still_work(client):
    assert client.get("/health").status_code == 200
    assert client.get("/docs").status_code == 200
    assert client.get("/ui/").status_code == 200
    assert client.get("/v1/checks").status_code in (200, 401)


def test_every_page_has_its_own_address(client):
    for path in ("/check", "/review", "/review/abc", "/customers/KYC%2F1", "/profiles", "/profiles/kyc", "/templates", "/templates/kyc", "/settings", "/users", "/account"):
        res = client.get(path)
        assert res.status_code == 200 and 'src="/app.js"' in res.text, path
    assert client.get("/nothing-here").status_code == 404
    # a reference with a slash reaches the customer route (not an unknown address)
    assert client.get("/v1/customers/KYC%2F1").json()["detail"] == "No documents for this customer"
