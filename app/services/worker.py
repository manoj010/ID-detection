"""Background checks: POST /v1/checks with mode=async returns at once; a worker runs the engines
and, if a callback_url was given, POSTs the finished result there.

Checks of the same customer run one after another, so each sees the ones before it. A check left
'processing' by a restart is picked up again on start-up.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor

import httpx
from sqlalchemy import select

from app.config import get_settings
from app.db import session_factory
from app.models import Check

log = logging.getLogger(__name__)

_executor: ThreadPoolExecutor | None = None
_futures: set[Future] = set()
_ref_locks: dict[str, threading.Lock] = {}
_guard = threading.Lock()
RETRY_DELAYS = (2, 10, 30)


def _pool() -> ThreadPoolExecutor:
    global _executor
    with _guard:
        if _executor is None:
            _executor = ThreadPoolExecutor(max_workers=get_settings().check_workers, thread_name_prefix="check")
        return _executor


def _lock_for(ref: str | None) -> threading.Lock:
    with _guard:
        return _ref_locks.setdefault(ref or "", threading.Lock()) if ref else threading.Lock()


def process_now(db, check: Check) -> Check:
    """Run a check in the request (sync mode), in turn with the customer's background checks."""
    from app.services.checks import process_check

    ref = check.external_ref
    with _lock_for(ref):
        db.commit()  # end any open transaction so the work sees checks committed while waiting
        return process_check(db, check)


def submit(check_id: str) -> None:
    fut = _pool().submit(_run, check_id)
    with _guard:
        _futures.add(fut)
    fut.add_done_callback(lambda f: _futures.discard(f))


def submit_many(check_ids: list[str]) -> None:
    """Run these checks one after another, in this order (a batch: each sees the ones before it)."""
    def run_all():
        for cid in check_ids:
            _run(cid)
    fut = _pool().submit(run_all)
    with _guard:
        _futures.add(fut)
    fut.add_done_callback(lambda f: _futures.discard(f))


def submit_callback(check_id: str) -> None:
    """Send the callback for an already finished (synchronous) check without blocking the request."""
    fut = _pool().submit(_callback_only, check_id)
    with _guard:
        _futures.add(fut)
    fut.add_done_callback(lambda f: _futures.discard(f))


def _callback_only(check_id: str) -> None:
    from app.services.checks import serialize

    with session_factory()() as db:
        check = db.get(Check, check_id)
        if check and check.callback_url:
            check.callback_status = send_callback(check.callback_url, serialize(check), secret=_secret_for(db, check))
            db.commit()


def wait_idle(timeout: float = 30) -> None:
    """Block until queued checks are done (tests, shutdown)."""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        with _guard:
            pending = [f for f in _futures if not f.done()]
        if not pending:
            return
        pending[0].result(timeout=max(0.1, end - time.monotonic()))


def shutdown() -> None:
    global _executor
    with _guard:
        ex, _executor = _executor, None
    if ex:
        ex.shutdown(wait=False, cancel_futures=True)


def resume_unfinished() -> int:
    """Queue checks a restart left in 'processing'."""
    with session_factory()() as db:
        ids = db.scalars(select(Check.id).where(Check.status == "processing").order_by(Check.created_at)).all()
    for cid in ids:
        submit(cid)
    if ids:
        log.info("Resuming %d unfinished checks", len(ids))
    return len(ids)


def _run(check_id: str) -> None:
    from app.services.checks import PROGRESS, process_check, serialize

    with session_factory()() as db:
        check = db.get(Check, check_id)
        if check is None or check.status != "processing":
            return
        ref = check.external_ref

    # Take the customer's lock BEFORE opening the session that does the work: a transaction
    # started earlier would not see a check of the same customer committed while waiting
    # (MySQL's repeatable-read snapshot), and the comparison would miss it.
    with _lock_for(ref):
        with session_factory()() as db:
            check = db.get(Check, check_id)
            if check is None or check.status != "processing":
                return
            try:
                process_check(db, check)
            except Exception as exc:
                log.exception("Check %s failed", check_id)
                db.rollback()
                PROGRESS.pop(check_id, None)
                check = db.get(Check, check_id)
                check.status, check.verdict, check.flagged = "error", "inconclusive", True
                check.flag_reasons = ["processing_failed"]
                check.notes = [f"processing_error:{str(exc)[:200]}"]
                db.commit()
            url, payload, secret = check.callback_url, serialize(check), _secret_for(db, check)

    if url:  # outside the lock: a slow receiver must not hold up the customer's next check
        status = send_callback(url, payload, secret=secret)
        with session_factory()() as db:
            db.get(Check, check_id).callback_status = status
            db.commit()


def _secret_for(db, check) -> str | None:
    """The profile's own callback secret, if it has one."""
    from app.models import Profile
    from app.services import profiles

    profile = db.get(Profile, check.profile_id) if check.profile_id else None
    return profiles.effective(db, profile).callback_secret


def signature(body: bytes, secret: str | None = None) -> str:
    s = get_settings()
    secret = (secret or s.webhook_secret or s.api_key or "").encode()
    return "sha256=" + hmac.new(secret, body, hashlib.sha256).hexdigest()


def send_callback(url: str, check: dict, delays=RETRY_DELAYS, secret: str | None = None) -> str:
    """POST the result; retry on failure. Returns a short status for the record."""
    body = json.dumps({"event": "check.completed", "check": check}, ensure_ascii=False, default=str).encode()
    headers = {"Content-Type": "application/json", "X-IDVerify-Event": "check.completed",
               "X-IDVerify-Signature": signature(body, secret)}
    last = ""
    for attempt, delay in enumerate((0, *delays)):
        if delay:
            time.sleep(delay)
        try:
            res = httpx.post(url, content=body, headers=headers, timeout=15)
            if res.status_code < 300:
                return f"delivered {res.status_code} (attempt {attempt + 1})"
            last = f"HTTP {res.status_code}"
        except httpx.HTTPError as exc:
            last = str(exc)[:150]
        log.warning("Callback to %s failed (attempt %d): %s", url, attempt + 1, last)
    return f"failed after {len(delays) + 1} attempts: {last}"[:255]
