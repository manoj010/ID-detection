"""Dashboard numbers, results and the CSV export, each limited to the caller's APIs."""

from tests.conftest import upload_check
from tests.test_ownership import as_admin, as_user, two_users  # noqa: F401  (fixture)
from tests.test_users import signed_out  # noqa: F401  (fixture)


def test_numbers_are_limited_to_your_own_apis(two_users):  # noqa: F811
    client, made, _ = two_users
    as_user(client, "sita")
    client.post("/v1/checks", files={"image": ("x.png", b"nope", "image/png")})
    mine = client.get("/v1/stats").json()
    assert mine["totals"]["documents"] == 1 and mine["totals"]["refused"] == 1 and mine["totals"]["calls"] == 2
    assert [a["api"] for a in mine["by_api"]] == ["kyc"]
    assert sum(d["documents"] for d in mine["by_day"]) == 1 and len(mine["by_day"]) == 30
    assert mine["recent_refusals"][0]["status"] == 422
    assert mine["usage"]["used"] == 1 and mine["usage"]["apis"] == 1
    assert client.get("/v1/stats?profile=kyc-ram").json()["totals"]["documents"] == 0
    assert [r["id"] for r in client.get("/v1/stats/results").json()["items"]] == [made["sita"]["check"]]
    csv = client.get("/v1/stats/export.csv").text
    assert made["sita"]["check"] in csv and made["ram"]["check"] not in csv

    as_admin(client)
    everything = client.get("/v1/stats").json()
    assert everything["totals"]["documents"] == 3 and everything["usage"] is None


def test_a_key_cannot_read_them_and_dates_are_checked(two_users):  # noqa: F811
    client, made, _ = two_users
    client.cookies.clear()
    assert client.get("/v1/stats", headers={"X-API-Key": made["sita"]["key"]}).status_code == 403
    as_admin(client)
    assert client.get("/v1/stats?start=2026-02-01&end=2026-01-01").status_code == 422
    assert client.get("/v1/stats/results?start=2000-01-01&end=2000-01-31").json()["total"] == 0


def test_the_export_does_not_let_a_spreadsheet_run_text(client, engines):
    engines.docshield.result["fields"] = {"full_name_en": "=HYPERLINK(1)"}
    upload_check(client, external_ref="@cmd")
    text = client.get("/v1/stats/export.csv").text
    assert "'=HYPERLINK(1)" in text and "'@cmd" in text
