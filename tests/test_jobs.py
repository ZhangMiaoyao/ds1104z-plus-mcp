from __future__ import annotations

import threading
import time

import pytest

from ds1104z_mcp.config import Settings
from ds1104z_mcp.errors import ScopeError, ValidationError
from ds1104z_mcp.server import JobManager, ServerContext, _JobCancelled, build_server


def _wait_idle(manager: JobManager, timeout: float = 2.0) -> None:
    deadline = time.monotonic() + timeout
    while manager.busy.is_set():
        if time.monotonic() > deadline:
            raise AssertionError("后台任务未在限定时间内释放仪器租约")
        time.sleep(0.01)


def test_job_manager_holds_busy_before_worker_runs():
    manager = JobManager()
    started = threading.Event()
    release = threading.Event()

    def target(job_id: str) -> dict:
        started.set()
        assert release.wait(2.0)
        return {"capture_id": "CAP-1"}

    job = manager.start(target, source="D0", start_frame=1)
    assert job["status"] in ("queued", "running")
    assert manager.busy.is_set()
    with pytest.raises(ValidationError, match="已有后台"):
        manager.start(lambda job_id: {})

    assert started.wait(2.0)
    release.set()
    _wait_idle(manager)
    snapshot = manager.status(job["job_id"])
    assert snapshot["status"] == "completed"
    assert snapshot["result"]["capture_id"] == "CAP-1"
    assert snapshot["capture_id"] == "CAP-1"


def test_job_manager_cancel_marks_worker_cancelled():
    manager = JobManager()
    started = threading.Event()
    release = threading.Event()

    def target(job_id: str) -> dict:
        started.set()
        assert release.wait(2.0)
        if manager.cancel_requested(job_id):
            raise _JobCancelled()
        return {}

    job = manager.start(target)
    assert started.wait(2.0)
    cancelled = manager.cancel(job["job_id"])
    assert cancelled["status"] == "cancelling"
    release.set()
    _wait_idle(manager)
    snapshot = manager.status(job["job_id"])
    assert snapshot["status"] == "cancelled"
    assert snapshot["cancel_requested"] is True


def test_job_manager_thread_start_failure_releases_lease(monkeypatch):
    manager = JobManager()

    def fail_start(self):
        raise RuntimeError("thread boom")

    monkeypatch.setattr(threading.Thread, "start", fail_start)
    with pytest.raises(RuntimeError, match="thread boom"):
        manager.start(lambda job_id: {})
    assert manager.busy.is_set() is False
    jobs = manager.list()["jobs"]
    assert len(jobs) == 1
    assert jobs[0]["status"] == "failed"
    assert "thread boom" in jobs[0]["error"]


def test_job_manager_thread_construction_failure_releases_lease(monkeypatch):
    manager = JobManager()

    def boom(*args, **kwargs):
        raise RuntimeError("thread construct boom")

    monkeypatch.setattr(threading, "Thread", boom)
    with pytest.raises(RuntimeError, match="thread construct boom"):
        manager.start(lambda job_id: {})
    assert manager.busy.is_set() is False
    jobs = manager.list()["jobs"]
    assert len(jobs) == 1
    assert jobs[0]["status"] == "failed"
    assert "thread construct boom" in jobs[0]["error"]


def _find_context(value, seen=None):
    if seen is None:
        seen = set()
    if id(value) in seen:
        return None
    seen.add(id(value))
    if isinstance(value, ServerContext):
        return value
    if callable(value):
        for cell in getattr(value, "__closure__", None) or ():
            try:
                found = _find_context(cell.cell_contents, seen)
            except ValueError:
                continue
            if found is not None:
                return found
    return None


def test_foreground_waiting_for_session_lock_is_rejected(tmp_path):
    settings = Settings(
        host=None,
        capture_dir=tmp_path / "captures",
        log_dir=tmp_path / "logs",
        auto_connect=True,
    )
    mcp = build_server(settings)
    tool = next(t for t in mcp._tool_manager.list_tools() if t.name == "scope_run")
    context = _find_context(tool.fn)
    assert context is not None

    class FakeSession:
        def __init__(self):
            self.lock = threading.RLock()
            self.calls = []

        def call(self, function):
            self.calls.append(function)
            return "called"

    fake = FakeSession()
    context.session = fake
    outcome: dict = {}

    def worker():
        try:
            tool.fn()
        except Exception as exc:  # noqa: BLE001 - asserted below
            outcome["error"] = exc

    with context.session.lock:
        thread = threading.Thread(target=worker)
        thread.start()
        time.sleep(0.1)  # let the worker block on session.lock
        context.jobs.busy.set()
    thread.join(5)
    context.jobs.busy.clear()

    assert isinstance(outcome.get("error"), ScopeError)
    assert fake.calls == []
