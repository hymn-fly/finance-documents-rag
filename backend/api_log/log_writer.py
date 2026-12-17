"""Append request log events to backend/logs/YYYY-MM-DD.jsonl."""

import logging
import threading
from datetime import date
from pathlib import Path

from api_log.schemas import ApiLogEvent

logger = logging.getLogger(__name__)

API_LOG_DIRECTORY = Path(__file__).resolve().parent.parent / "logs"

# FastAPI runs sync endpoints on a thread pool; one lock keeps two requests' lines from interleaving.
log_file_lock = threading.Lock()


def get_api_log_path(log_directory: Path, event_date: date) -> Path:
    return log_directory / f"{event_date.isoformat()}.jsonl"


def append_api_log_event(event: ApiLogEvent) -> None:
    """Write one line; a failed write is reported to the server log and never stops the answer."""
    log_path = get_api_log_path(API_LOG_DIRECTORY, event.ts.date())
    log_line = event.model_dump_json(exclude_none=True)

    try:
        with log_file_lock:
            log_path.parent.mkdir(parents=True, exist_ok=True)
            with log_path.open("a", encoding="utf-8") as log_file:
                log_file.write(log_line + "\n")
    except Exception:
        logger.exception("request log write failed: %s", log_path)
