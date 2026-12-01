"""
Docker entrypoint script for exporting transactions to monthly CSV files.

Reads from the SQLite database and writes per-month CSV files to /data/exports,
then uploads them to a WebDAV remote using rclone. Only files whose content has
changed are rewritten locally; rclone handles syncing to the remote.

Rclone is configured via the standard RCLONE_CONFIG_WEBDAV_* environment variables
(set in .env), which define a remote named "webdav" automatically.

Environment variables:
    DATABASE_URL                - Optional. SQLAlchemy database URL. Defaults to sqlite:////data/simplefin.db
    EXPORT_DIR                  - Optional. Local directory to write CSV files. Defaults to /data/exports
    RCLONE_CONFIG_WEBDAV_TYPE   - Required. Must be "webdav".
    RCLONE_CONFIG_WEBDAV_URL    - Required. WebDAV server URL.
    RCLONE_CONFIG_WEBDAV_USER   - Required. WebDAV username.
    RCLONE_CONFIG_WEBDAV_PASS   - Required. WebDAV password (rclone-obscured).
    RCLONE_CONFIG_WEBDAV_VENDOR - Optional. WebDAV vendor (e.g. "nextcloud", "other").
    RCLONE_REMOTE_PATH          - Optional. Subdirectory on the remote to copy exports into. Defaults to empty (remote root).
"""

import logging
import os
import subprocess
from time import sleep

from pysimplefin import DatabaseManager, TransactionExporter

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%dT%H:%M:%S",
)
logger = logging.getLogger(__name__)


def rclone_copy(source_dir: str, remote_path: str) -> None:
    """Copy source_dir to the rclone 'webdav' remote (configured via RCLONE_CONFIG_WEBDAV_* env vars)."""
    destination = f"webdav:{remote_path}"
    logger.info("Uploading exports via rclone: %s -> %s", source_dir, destination)
    command = [
        "rclone", "copy", source_dir, destination, "--transfers=4", "-v",
        "--retries=1", "--low-level-retries=1",
    ]
    # Retry the entire command: rclone's own retries don't cover remote setup failures.
    for attempt in range(1, 4):
        try:
            subprocess.run(command, check=True, timeout=6 * 60)
            break
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
            if attempt == 3:
                raise
            logger.warning("Upload attempt %d/3 failed; retrying local CSVs in 30s", attempt)
            sleep(30)
    logger.info("Upload complete.")


def upload(export_dir: str) -> None:
    for var in (
        "RCLONE_CONFIG_WEBDAV_TYPE",
        "RCLONE_CONFIG_WEBDAV_URL",
        "RCLONE_CONFIG_WEBDAV_USER",
        "RCLONE_CONFIG_WEBDAV_PASS",
    ):
        if not os.environ.get(var):
            raise ValueError(f"Required environment variable {var} is not set.")

    rclone_copy(export_dir, os.environ.get("RCLONE_REMOTE_PATH", ""))


def export(export_dir: str) -> None:
    database_url = os.environ.get("DATABASE_URL", "sqlite:////data/simplefin.db")
    logger.info("Starting monthly CSV export...")
    logger.info("Database: %s", database_url)
    logger.info("Export dir: %s", export_dir)

    with DatabaseManager(database_url) as db:
        exporter = TransactionExporter(db)
        result = exporter.to_monthly_csvs(output_dir=export_dir)

    logger.info("Total transactions: %d", result["total"])
    logger.info("Files written (changed): %d", result["written"])
    logger.info("Files skipped (unchanged): %d", result["skipped"])

    logger.info("Export complete.")


def main():
    export_dir = os.environ.get("EXPORT_DIR", "/data/exports")
    export(export_dir)
    upload(export_dir)


if __name__ == "__main__":
    main()
