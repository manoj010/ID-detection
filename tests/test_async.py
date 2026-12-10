"""Background checks and result callbacks."""

import hashlib
import hmac
import json

import httpx

from app.db import session_factory
from app.services import checks as svc
from app.services import worker
from tests.conftest import CLIENT, png, upload_check


class Recorder:
    def __init__(self, responses=(200,)):
        self.calls, self.responses = [], list(responses)

    def __call__(self, url, content=None, headers=None, timeout=None):
        self.calls.append({"url": url, "body": content, "headers": headers})
        code = self.responses.pop(0) if self.responses else 200
        if code == "error":
            raise httpx.ConnectError("refused")
        return httpx.Response(code)


def test_async_check_answers_at_once_then_finishes(client, engines):
    res = upload_check(client, doc_type="passport", external_ref="kyc-9", mode="async")
    assert res.status_code == 202
    body = res.json()
    assert body["status"] == "processing" and body["verdict"] == "processing"
    worker.wait_idle()
    done = client.get(f"/v1/checks/{body['id']}", headers=CLIENT).json()
    assert done["status"] == "done" and done["verdict"] == "likely_real"
    assert done["docshield"]["verdict"] == "real"


def test_callback_is_signed_and_recorded(client, engines, monkeypatch):
    rec = Recorder()
    monkeypatch.setattr(worker.httpx, "post", rec)
    body = upload_check(client, mode="async", callback_url="https://lianinbox.test/hook").json()
    worker.wait_idle()
    assert len(rec.calls) == 1
    call = rec.calls[0]
    payload = json.loads(call["body"])
    assert payload["event"] == "check.completed" and payload["check"]["id"] == body["id"]
    assert payload["check"]["status"] == "done"
    expected = "sha256=" + hmac.new(b"", call["body"], hashlib.sha256).hexdigest()  # no secret set in tests
    assert call["headers"]["X-IDVerify-Signature"] == expected
    done = client.get(f"/v1/checks/{body['id']}", headers=CLIENT).json()
    assert done["callback"]["status"].startswith("delivered 200")


def test_sync_check_with_callback_also_notifies(client, engines, monkeypatch):
    rec = Recorder()
    monkeypatch.setattr(worker.httpx, "post", rec)
    body = upload_check(client, callback_url="https://lianinbox.test/hook").json()
    assert body["status"] == "done"
    worker.wait_idle()
    assert json.loads(rec.calls[0]["body"])["check"]["id"] == body["id"]


def test_callback_retries_then_gives_up(monkeypatch):
    rec = Recorder(["error", 500, 502])
    monkeypatch.setattr(worker.httpx, "post", rec)
    assert worker.send_callback("https://x.test", {"id": "1"}, delays=(0, 0)).startswith("failed after 3 attempts")
    rec = Recorder([500, 200])
    monkeypatch.setattr(worker.httpx, "post", rec)
    assert worker.send_callback("https://x.test", {"id": "1"}, delays=(0,)) == "delivered 200 (attempt 2)"


def test_bad_callback_url_is_refused(client, engines):
    res = upload_check(client, callback_url="file:///etc/passwd")
    assert res.status_code == 422


def test_crash_while_processing_marks_the_check(client, engines, monkeypatch):
    def boom(db, check):
        raise RuntimeError("disk full")
    monkeypatch.setattr(svc, "process_check", boom)
    body = upload_check(client, mode="async").json()
    worker.wait_idle()
    done = client.get(f"/v1/checks/{body['id']}", headers=CLIENT).json()
    assert done["status"] == "error" and done["flagged"] is True
    assert done["flag_reasons"] == ["processing_failed"]


def test_unfinished_checks_resume_after_restart(client, engines):
    with session_factory()() as db:
        check = svc.create_check(db, content=png((7, 1, 1)), doc_type="passport", external_ref=None, source="api")
        cid = check.id
    assert client.get("/v1/checks?status=processing", headers=CLIENT).json()["total"] == 1
    assert worker.resume_unfinished() == 1
    worker.wait_idle()
    assert client.get(f"/v1/checks/{cid}", headers=CLIENT).json()["status"] == "done"


def test_a_check_still_processing_is_not_compared(client, engines):
    with session_factory()() as db:
        svc.create_check(db, content=png((8, 1, 1)), doc_type="passport", external_ref="kyc-5", source="api")
    body = upload_check(client, color=(9, 1, 1), external_ref="kyc-5").json()
    assert body["rules"]["identity"]["documents"] == []
    assert body["rules"]["duplicates"]["matches"] == []


def test_a_finished_check_can_be_run_again_as_another_type(client, engines):
    first = upload_check(client, doc_type="national_id_front").json()
    engines.docshield.result = {**engines.docshield.result, "verdict": "fake"}
    res = client.post(f"/v1/checks/{first['id']}/rerun", json={"doc_type": "national_id_back"})
    assert res.status_code == 202 and res.json()["status"] == "processing"
    worker.wait_idle()
    again = client.get(f"/v1/checks/{first['id']}").json()
    assert again["id"] == first["id"] and again["doc_type"] == "national_id_back"
    assert engines.docshield.doc_type == "national_id_back" and again["docshield"]["verdict"] == "fake"
    assert client.post("/v1/checks/nope/rerun", json={}).status_code == 404
