import subprocess
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import Mock

import pytest


@pytest.fixture
def worker(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "docker"))
    import worker

    monkeypatch.setattr(worker, "STATE", tmp_path / ".publish-state")
    monkeypatch.setattr(worker, "EXPORT_DIR", str(tmp_path / "exports"))
    return worker


def test_daily_schedule_and_upload_only_recovery(worker, monkeypatch, caplog):
    def at(hour, minute=0):
        return datetime(2026, 7, 12, hour, minute, tzinfo=UTC)

    schedule = "15 6,18 * * *"
    calls = []
    monkeypatch.setattr(worker.subprocess, "run", lambda *args, **kwargs: calls.append("sync"))
    monkeypatch.setattr(worker, "export", lambda path: calls.append("export"))

    def fail_upload(path):
        calls.append("upload")
        raise subprocess.CalledProcessError(1, "rclone")

    monkeypatch.setattr(worker, "upload", fail_upload)
    worker.run_due(at(6, 14), schedule)
    assert calls == []
    worker.run_due(at(6, 15), schedule)
    assert "Scheduled publish missed" in caplog.text
    with pytest.raises(SystemExit, match="upload-pending"):
        worker.healthcheck(at(6, 45), schedule)
    worker.run_due(at(7), schedule)
    assert calls == ["sync", "export", "upload"]

    monkeypatch.setattr(worker, "upload", lambda path: calls.append("upload"))
    worker.retry_upload()
    assert calls == ["sync", "export", "upload", "upload"]
    worker.healthcheck(at(7), schedule)
    worker.run_due(at(18, 15), schedule)
    assert calls[-3:] == ["sync", "export", "upload"]
    assert len(calls) == 7
    worker.healthcheck(at(18, 45), schedule)


def test_existing_daily_publish_is_not_repeated(worker, monkeypatch):
    worker.STATE.write_text("2026-07-12 published\n")
    sync = Mock()
    monkeypatch.setattr(worker.subprocess, "run", sync)
    now = datetime(2026, 7, 12, 5, 30, tzinfo=UTC)
    worker.run_due(now, "0 5 * * *")
    worker.healthcheck(now, "0 5 * * *")
    sync.assert_not_called()


def test_upload_attempts_are_bounded(worker, monkeypatch):
    import csv_export

    run = Mock(side_effect=subprocess.CalledProcessError(1, "rclone"))
    sleep = Mock()
    monkeypatch.setattr(csv_export.subprocess, "run", run)
    monkeypatch.setattr(csv_export, "sleep", sleep)

    with pytest.raises(subprocess.CalledProcessError):
        csv_export.rclone_copy(worker.EXPORT_DIR, "existing folder")

    assert run.call_count == 3
    for call in run.call_args_list:
        assert call.args[0][:4] == ["rclone", "copy", worker.EXPORT_DIR, "webdav:existing folder"]
        assert call.kwargs == {"check": True, "timeout": 360}
    assert [call.args for call in sleep.call_args_list] == [(30,), (30,)]
