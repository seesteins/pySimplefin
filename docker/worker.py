"""Run the daily sync, export and publish in a single Compose worker."""

import fcntl
import logging
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from time import sleep

from csv_export import export, upload

logger = logging.getLogger(__name__)
STATE = Path('/data/.publish-state')
EXPORT_DIR = os.environ.get('EXPORT_DIR', '/data/exports')


def read_state() -> tuple[str, str]:
    if not STATE.exists():
        return '', ''
    day, phase = STATE.read_text().split()
    return day, phase


def write_state(day: str, phase: str) -> None:
    temp = STATE.with_suffix('.tmp')
    temp.write_text(f'{day} {phase}\n')
    temp.replace(STATE)


def publish(day: str) -> None:
    upload(EXPORT_DIR)
    write_state(day, 'published')
    logger.info('Published daily exports for %s UTC', day)


def run_due(now: datetime) -> None:
    if now.hour < 5:
        return
    day = now.date().isoformat()
    with STATE.with_suffix('.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if read_state()[0] >= day:
            return
        write_state(day, 'started')
        logger.info('Starting daily job for %s UTC', day)
        try:
            subprocess.run([sys.executable, 'database_sync.py'], check=True, timeout=5 * 60)
            export(EXPORT_DIR)
            write_state(day, 'upload-pending')
            publish(day)
        except Exception:
            logger.exception('Daily publish missed for %s UTC (state: %s)', day, read_state()[1])


def retry_upload() -> None:
    with STATE.with_suffix('.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        day, phase = read_state()
        if phase != 'upload-pending':
            sys.exit('No completed export is pending upload.')
        publish(day)


def healthcheck(now: datetime) -> None:
    if now.hour == 5 and now.minute < 30:
        return
    expected = (now - timedelta(hours=5)).date().isoformat()
    day, phase = read_state()
    if day < expected or phase != 'published':
        sys.exit(f'Missing publish for {expected} UTC; last state: {day} {phase}')


def main() -> None:
    if sys.argv[1:] == ['healthcheck']:
        healthcheck(datetime.now(UTC))
    elif sys.argv[1:] == ['retry-upload']:
        retry_upload()
    elif not sys.argv[1:]:
        logger.info('Worker ready; daily job is due at 05:00 UTC')
        while True:
            run_due(datetime.now(UTC))
            sleep(30)
    else:
        sys.exit('Usage: worker.py [healthcheck|retry-upload]')


if __name__ == '__main__':
    main()
