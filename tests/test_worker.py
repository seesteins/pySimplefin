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

    calls = []
    monkeypatch.setattr(worker.subprocess, "run", lambda *args, **kwargs: calls.append("sync"))
    monkeypatch.setattr(worker, "export", lambda path: calls.append("export"))

    def fail_upload(path):
        calls.append("upload")
        raise subprocess.CalledProcessError(1, "rclone")

    monkeypatch.setattr(worker, "upload", fail_upload)
    worker.run_due(at(4, 59))
    assert calls == []
    worker.run_due(at(5))
    assert "Daily publish missed" in caplog.text
    with pytest.raises(SystemExit, match="upload-pending"):
        worker.healthcheck(at(5, 30))
    worker.run_due(at(6))
    assert calls == ["sync", "export", "upload"]

    monkeypatch.setattr(worker, "upload", lambda path: calls.append("upload"))
    worker.retry_upload()
    assert calls == ["sync", "export", "upload", "upload"]
    worker.healthcheck(at(6))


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
