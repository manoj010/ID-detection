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
from app.models import Check, SelfieSession

log = logging.getLogger(__name__)

_executor: ThreadPoolExecutor | None = None
_callbacks: ThreadPoolExecutor | None = None  # apart, so a receiver that is down cannot hold up checks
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


def _callback_pool() -> ThreadPoolExecutor:
    global _callbacks
    with _guard:
        if _callbacks is None:
            _callbacks = ThreadPoolExecutor(max_workers=4, thread_name_prefix="callback")
        return _callbacks


def _track(fut: Future) -> None:
    with _guard:
        _futures.add(fut)
    fut.add_done_callback(lambda f: _futures.discard(f))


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
    _track(_pool().submit(_run, check_id))


def submit_many(check_ids: list[str]) -> None:
    """Run these checks one after another, in this order (a batch: each sees the ones before it)."""
    def run_all():
        for cid in check_ids:
            _run(cid)
    _track(_pool().submit(run_all))


def submit_callback(check_id: str) -> None:
    """Send the callback for an already finished (synchronous) check without blocking the request."""
    _track(_callback_pool().submit(_callback_only, check_id))


def _callback_only(check_id: str) -> None:
    from app.services.checks import serialize

    with session_factory()() as db:
        check = db.get(Check, check_id)
        if check and check.callback_url:
            check.callback_status = send_callback(check.callback_url, serialize(check), secret=_secret_for(db, check))
            db.commit()


def wait_idle(timeout: float = 30) -> None:
    """Block until queued checks and callbacks are done (tests, shutdown)."""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        with _guard:
            pending = [f for f in _futures if not f.done()]
        if not pending:
            return
        pending[0].result(timeout=max(0.1, end - time.monotonic()))


def shutdown() -> None:
    global _executor, _callbacks
    with _guard:
        pools, _executor, _callbacks = (_executor, _callbacks), None, None
    for ex in pools:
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
    from app.services.checks import PROGRESS, process_check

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
                if check is None:  # deleted while it ran
                    return
                check.status, check.verdict, check.flagged = "error", "inconclusive", True
                check.flag_reasons = ["processing_failed"]
                check.notes = [f"processing_error:{str(exc)[:200]}"]
                db.commit()
            url = check.callback_url
            session_id = db.scalar(select(SelfieSession.id).where(SelfieSession.selfie_check_id == check_id))

    if url:
        submit_callback(check_id)
    if session_id:  # the selfie is a session's last check
        submit_session_callback(session_id)


def submit_session_callback(session_id: str) -> None:
    _track(_callback_pool().submit(_session_callback, session_id))


def _session_callback(session_id: str) -> None:
    from app.services import selfie

    with session_factory()() as db:
        session = db.get(SelfieSession, session_id)
        if session and session.callback_url:
            session.callback_status = send_callback(session.callback_url, selfie.serialize(db, session),
                                                    secret=_secret_for(db, session),
                                                    event="selfie.completed", name="session")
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


def send_callback(url: str, check: dict, delays=RETRY_DELAYS, secret: str | None = None,
                  event: str = "check.completed", name: str = "check") -> str:
    """POST the result; retry on failure. Returns a short status for the record."""
    body = json.dumps({"event": event, name: check}, ensure_ascii=False, default=str).encode()
    headers = {"Content-Type": "application/json", "X-IDVerify-Event": event,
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
