"""PDF BAST, dashboard, email pengingat, P3 (tidak memblokir) dan P4 (satu pengirim)."""
import asyncio
import inspect
import json
import time
from pathlib import Path

import pytest
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.api.v1.endpoints import reminders as reminder_endpoints
from app.api.v1.endpoints import uploads as upload_endpoints
from app.api.v1.signed_documents import discard_if_rejected, store_signed_document
from app.core import scheduler
from app.core.config import settings
from app.core.locking import exclusive_lock
from helpers import ADMIN_EMAIL, day, execute, query, run_together, scalar


# ── Dokumen & dashboard ──

def test_pdf_documents(api):
    unit = api.component(quantity=40)
    borrow = api.borrowed(unit, unit["item_ids"][:35])  # lampiran lebih dari satu halaman
    record = api.create_return(borrow)
    handover = api.handover(unit["item_ids"][35:37])
    for url in (f"/borrow/transactions/{borrow['id']}", f"/returns/{record['id']}", f"/handovers/{handover['id']}"):
        response = api.get(f"{url}/document")
        assert response.status_code == 200
        assert response.content.startswith(b"%PDF") and "attachment" in response.headers["content-disposition"]


def test_signed_document_rules(api, client):
    unit = api.component()
    borrow = api.borrow(unit, unit["item_ids"][:1])
    url = f"/borrow/transactions/{borrow['id']}/document"
    assert api.post(url, files={"file": ("a.exe", b"MZ")}).status_code == 400
    assert api.post(url, files={"file": ("a.pdf", b"0" * (10 * 1024 * 1024 + 1))}).status_code == 400
    api.data(api.upload_document("borrow", borrow["id"]))
    api.data(api.put(f"/borrow/transactions/{borrow['id']}/approve"))
    assert api.upload_document("borrow", borrow["id"]).status_code == 400


# ── File dihapus hanya setelah data tersimpan ──

DOCUMENT_OWNERS = {
    "borrow": ("/borrow/transactions", "borrow_transactions"),
    "return": ("/returns", "returns"),
    "handover": ("/handovers", "handovers"),
}


def _stored(path: str) -> Path:
    return Path(settings.UPLOAD_DIR) / path


def _record_with_document(api, kind: str) -> tuple[dict, str]:
    unit = api.component()
    if kind == "borrow":
        record = api.borrow(unit, unit["item_ids"][:1])
    elif kind == "return":
        record = api.create_return(api.borrowed(unit, unit["item_ids"][:1]))
    else:
        record = api.handover(unit["item_ids"][:1])
    return record, api.data(api.upload_document(kind, record["id"]))["signed_document"]


@pytest.mark.parametrize("kind", ["borrow", "return", "handover"])
def test_replacing_a_document_removes_the_old_file(api, kind):
    record, first = _record_with_document(api, kind)
    second = api.data(api.upload_document(kind, record["id"]))["signed_document"]
    assert first != second and not _stored(first).exists() and _stored(second).exists()


@pytest.mark.parametrize("kind", ["return", "handover"])
def test_deleting_a_record_removes_its_document(api, kind):
    record, path = _record_with_document(api, kind)
    assert api.delete(f"{DOCUMENT_OWNERS[kind][0]}/{record['id']}").status_code == 200
    assert not _stored(path).exists()


@pytest.mark.parametrize("kind, action", [
    ("borrow", "upload"), ("return", "upload"), ("handover", "upload"),
    ("return", "delete"), ("handover", "delete"),
])
def test_document_survives_when_saving_fails(api, monkeypatch, kind, action):
    record, path = _record_with_document(api, kind)
    url, table = DOCUMENT_OWNERS[kind]

    def broken_commit(self):
        raise RuntimeError("database mati")

    monkeypatch.setattr(Session, "commit", broken_commit)
    response = api.upload_document(kind, record["id"]) if action == "upload" else api.delete(f"{url}/{record['id']}")
    monkeypatch.undo()

    assert response.status_code == 500
    assert _stored(path).exists()
    assert scalar(f"SELECT signed_document FROM {table} WHERE id = :i", i=record["id"]) == path


def test_new_file_is_removed_when_the_transaction_rejects_it():
    path = store_signed_document(b"isi", ".pdf")
    with pytest.raises(HTTPException), discard_if_rejected(path):
        raise HTTPException(status_code=400, detail="status berubah")
    assert not _stored(path).exists()


def test_dashboard_numbers(api):
    unit = api.component(quantity=5)
    api.borrowed(unit, unit["item_ids"][:2])
    summary = api.data(api.get("/dashboard/summary"))
    assert summary["total_items"] == 5 and summary["active_borrows"] == 1
    assert summary["status_summary"]["borrowed"] == 2 and summary["status_summary"]["available"] == 3
    charts = api.data(api.get("/dashboard/charts"))
    assert len(charts["borrow_trend"]) == 12


# ── Email ──

def _overdue_borrow(api, count: int = 1) -> list[dict]:
    unit = api.component(quantity=count)
    borrows = []
    for item in unit["item_ids"]:
        borrows.append(api.borrowed(unit, [item], borrow_date=day(-9), expected_return_date=day(-2)))
    return borrows


def test_test_email_and_log(api, mailbox):
    assert api.post("/reminders/test-smtp", json={}).status_code == 200
    assert mailbox.recipients == [ADMIN_EMAIL]
    assert api.data(api.get("/reminders/logs"))[0]["status"] == "success"


def test_failed_email_is_recorded(api, mailbox):
    mailbox.error = "server menolak"
    assert api.post("/reminders/test-smtp", json={}).status_code == 500
    assert scalar("SELECT status FROM email_notification_logs") == "failed"


def test_due_scan_sends_once_per_day(api, mailbox):
    borrow = _overdue_borrow(api)[0]
    first = api.data(api.post("/reminders/trigger-check"))
    second = api.data(api.post("/reminders/trigger-check"))
    assert (first["emails_sent"], second["emails_sent"]) == (1, 0)
    assert borrow["transaction_number"] in mailbox.messages[0]["Subject"]
    assert api.data(api.post("/reminders/trigger-check?force=true"))["emails_sent"] == 1


@pytest.mark.parametrize("due_in, expected", [(2, 1), (0, 1), (-3, 1), (1, 0), (7, 0)])
def test_which_due_dates_trigger_a_reminder(api, mailbox, due_in, expected):
    unit = api.component()
    api.borrowed(unit, unit["item_ids"][:1], borrow_date=day(-10), expected_return_date=day(due_in))
    api.data(api.post("/reminders/trigger-check"))
    assert len(mailbox.messages) == expected


def test_email_log_details_are_valid_json(api, mailbox):
    unit = api.component()
    borrow = api.borrowed(unit, unit["item_ids"][:1])
    recipient = 'kotak"penuh\\@example.test'
    execute("UPDATE users SET email = :e", e=recipient)
    mailbox.error = "server menolak"
    api.post(f"/reminders/send-transaction/{borrow['id']}")
    (extra,), = query("SELECT extra_data FROM activity_logs WHERE activity LIKE 'Gagal mengirim%'")
    details = json.loads(extra)
    assert (details["recipient"], details["type"]) == (recipient, "manual")
    assert "log server" in details["error"]


def test_over_long_email_inputs_are_rejected(api):
    assert api.post("/reminders/test-smtp", json={"to_email": "a" * 101}).status_code == 422
    assert api.post(f"/reminders/send-transaction/1?notification_type={'k' * 51}").status_code == 422


# ── P4: hanya satu proses yang menjalankan pengingat harian ──

def test_p4_daily_job_is_skipped_while_another_process_runs_it(api, mailbox):
    _overdue_borrow(api)
    with exclusive_lock("due_reminder_job") as acquired:
        assert acquired
        scheduler._run_daily_due_reminders()
        assert mailbox.messages == []
    scheduler._run_daily_due_reminders()
    assert len(mailbox.messages) == 1


def test_p4_simultaneous_daily_jobs_send_no_duplicates(api, mailbox):
    _overdue_borrow(api, count=4)
    mailbox.delay = 0.2
    run_together(4, lambda _: scheduler._run_daily_due_reminders())
    assert len(mailbox.messages) == 4


def test_manual_check_during_the_daily_job_sends_no_duplicates(api, mailbox):
    _overdue_borrow(api, count=4)
    mailbox.delay = 0.3

    def act(index: int):
        if index == 0:
            return scheduler._run_daily_due_reminders()
        time.sleep(0.4)  # tombol ditekan saat jadwal harian sedang mengirim
        return api.post("/reminders/trigger-check")

    results = run_together(2, act)
    assert len(mailbox.messages) == 4
    assert api.data(results[1])["emails_sent"] == 0


def test_manual_check_gives_up_if_another_check_takes_too_long(api, mailbox, monkeypatch):
    _overdue_borrow(api)
    monkeypatch.setattr(reminder_endpoints, "MANUAL_CHECK_WAIT_SECONDS", 1)
    with exclusive_lock(scheduler.DUE_REMINDER_LOCK) as acquired:
        assert acquired
        response = api.post("/reminders/trigger-check")
    assert response.status_code == 409 and mailbox.messages == []
    assert api.data(api.post("/reminders/trigger-check"))["emails_sent"] == 1


# ── P3: pekerjaan lambat tidak memblokir server ──

@pytest.mark.parametrize("function", [
    upload_endpoints.upload_file,
    reminder_endpoints.test_smtp_endpoint,
    reminder_endpoints.trigger_due_check_endpoint,
    reminder_endpoints.send_transaction_alert_endpoint,
])
def test_p3_slow_endpoints_run_in_worker_threads(function):
    # Fungsi `def` biasa dijalankan FastAPI di thread pool, bukan di event loop
    assert not inspect.iscoroutinefunction(function)


def test_p3_daily_job_does_not_block_the_event_loop(monkeypatch):
    monkeypatch.setattr(scheduler, "_run_daily_due_reminders", lambda: time.sleep(0.5))

    async def measure() -> int:
        ticks = 0
        job = asyncio.create_task(scheduler.scheduled_daily_due_reminder_job())
        while not job.done():
            await asyncio.sleep(0.02)
            ticks += 1
        return ticks

    assert asyncio.run(measure()) >= 10


def test_reminders_skip_admins_without_email(api, mailbox):
    _overdue_borrow(api)
    execute("UPDATE users SET email = NULL")
    result = api.data(api.post("/reminders/trigger-check"))
    assert result["emails_sent"] == 0 and mailbox.messages == []
