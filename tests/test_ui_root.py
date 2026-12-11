"""The admin UI is the home page; the API routes and /ui/ keep working."""


def script(client):
    """The whole UI script: app.js and every module it loads. A missing module fails here."""
    import posixpath
    import re
    seen, todo = {}, ["/app.js"]
    while todo:
        path = todo.pop()
        if path in seen:
            continue
        res = client.get(path)
        assert res.status_code == 200 and "javascript" in res.headers["content-type"], path
        seen[path] = res.text
        todo += [posixpath.normpath(posixpath.join(posixpath.dirname(path), ref))
                 for ref in re.findall(r"^import (?:[^'\n]+ from )?'(\.[^']+)'", res.text, re.M)]
    return "\n".join(seen.values())


def test_home_page_is_the_ui(client):
    res = client.get("/")
    assert res.status_code == 200 and "text/html" in res.headers["content-type"] and "ID Verify" in res.text
    assert 'id="dark-mode-toggle"' in res.text
    assert 'id="account-dark-mode-toggle"' in res.text
    assert 'id="menu-theme-toggle"' in res.text
    assert 'id="access-dialog"' in res.text
    assert 'id="key-dialog"' in res.text
    assert 'id="template-dialog"' not in res.text and 'data-tab="project-access"' in res.text
    assert 'id="tab-rules"' not in res.text
    css = client.get("/styles.css")
    js = script(client)
    scan = client.get("/scan.js")
    assert css.status_code == 200 and ':root[data-theme="dark"]' in css.text and ".access-box" in css.text
    assert "id-verify-theme" in js and "faceStepFromCheck" in js and "mountDefaultRules" in js
    assert scan.status_code == 200 and "extract-face" in scan.text and "fly-face" in scan.text


def test_api_and_old_ui_address_still_work(client):
    assert client.get("/health").status_code == 200
    assert client.get("/docs").status_code == 200
    assert client.get("/ui/").status_code == 200
    assert client.get("/v1/checks").status_code in (200, 401)


def test_every_page_has_its_own_address(client):
    for path in ("/check", "/review", "/review/abc", "/customers/KYC%2F1", "/profiles", "/profiles/kyc", "/project-access", "/selfie-access", "/settings", "/users", "/account"):
        res = client.get(path)
        assert res.status_code == 200 and 'src="/app.js"' in res.text, path
    assert client.get("/nothing-here").status_code == 404
    # a reference with a slash reaches the customer route (not an unknown address)
    assert client.get("/v1/customers/KYC%2F1").json()["detail"] == "No documents for this customer"


def test_every_project_menu_entry_has_an_icon_to_copy(client):
    """app.js copies each entry's icon from the main menu while loading; a missing one stops the whole script."""
    import re
    page, js = client.get("/").text, script(client)
    pages = re.findall(r"\['(\w+)', '[^']+'\]", js.split("const WS_PAGES = ")[1].split("const wsTab")[0])
    assert pages
    for name in pages:
        tab = "profiles" if name in ("rules", "api") else name
        assert f'data-tab="{tab}"' in page, name


def test_every_element_the_script_listens_to_exists(client):
    """A listener on a missing element stops the whole script while it loads."""
    import re
    page, js = client.get("/").text, script(client)
    ids = set(re.findall(r"\$\('#([\w-]+)'\)\.addEventListener", js))
    assert ids
    assert not [i for i in ids if f'id="{i}"' not in page and f'id="{i}"' not in js]
