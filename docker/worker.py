"""Run the scheduled sync, export and publish in a single Compose worker."""

import fcntl
import logging
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from time import sleep

from croniter import croniter

from csv_export import export, upload

logger = logging.getLogger(__name__)
STATE = Path('/data/.publish-state')
EXPORT_DIR = os.environ.get('EXPORT_DIR', '/data/exports')


def read_state() -> tuple[str, str, str]:
    if not STATE.exists():
        return '', '', '-'
    slot, phase, *published = STATE.read_text().split()
    if not published:  # The old daily worker stored only a UTC date and phase.
        slot += 'T05:00:00+00:00'
        published = [slot if phase == 'published' else '-']
    return slot, phase, published[0]


def write_state(slot: str, phase: str, published: str) -> None:
    temp = STATE.with_suffix('.tmp')
    temp.write_text(f'{slot} {phase} {published}\n')
    temp.replace(STATE)


def publish(slot: str) -> None:
    upload(EXPORT_DIR)
    write_state(slot, 'published', slot)
    logger.info('Published exports for %s', slot)


def latest_slot(now: datetime, schedule: str) -> datetime:
    # get_prev is exclusive; include the current minute when it matches.
    return croniter(schedule, now + timedelta(microseconds=1)).get_prev(datetime)


def run_due(now: datetime, schedule: str) -> None:
    due = latest_slot(now, schedule)
    if due.date() < now.date():
        return
    slot = due.isoformat()
    with STATE.with_suffix('.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        last_slot, _, published = read_state()
        if last_slot >= slot:
            return
        write_state(slot, 'started', published)
        logger.info('Starting scheduled job for %s', slot)
        try:
            subprocess.run([sys.executable, 'database_sync.py'], check=True, timeout=5 * 60)
            export(EXPORT_DIR)
            write_state(slot, 'upload-pending', published)
            publish(slot)
        except Exception:
            logger.exception('Scheduled publish missed for %s (state: %s)', slot, read_state()[1])


def retry_upload() -> None:
    with STATE.with_suffix('.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        slot, phase, _ = read_state()
        if phase != 'upload-pending':
            sys.exit('No completed export is pending upload.')
        publish(slot)


def healthcheck(now: datetime, schedule: str) -> None:
    expected = latest_slot(now - timedelta(minutes=30), schedule).isoformat()
    slot, phase, published = read_state()
    if published < expected:
        sys.exit(f'Missing publish for {expected}; last state: {slot} {phase}; last publish: {published}')


def main() -> None:
    args = sys.argv[1:]
    if args == ['retry-upload']:
        retry_upload()
        return
    if args not in ([], ['healthcheck']):
        sys.exit('Usage: worker.py [healthcheck|retry-upload]')

    schedule = os.environ.get('PUBLISH_SCHEDULE', '')
    if len(schedule.split()) != 5 or not croniter.is_valid(schedule):
        sys.exit('PUBLISH_SCHEDULE must be a valid five-field UTC cron expression.')

    if args == ['healthcheck']:
        healthcheck(datetime.now(UTC), schedule)
    else:
        logger.info('Worker ready; publish schedule (UTC): %s', schedule)
        while True:
            run_due(datetime.now(UTC), schedule)
            sleep(30)


if __name__ == '__main__':
    main()
