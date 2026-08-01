"""Application logging helpers for local mock/selection runs."""

from __future__ import annotations

import logging
import os
import sys
from typing import Optional


DEFAULT_FORMAT = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
DEFAULT_DATEFMT = "%H:%M:%S"
NOISY_GET_PATHS = {
    "/api/queue",
    "/api/status",
    "/api/server_time",
}


def resolve_level(name: Optional[str] = None) -> int:
    raw = (name or os.environ.get("XSXK_LOG_LEVEL") or "INFO").strip().upper()
    return getattr(logging, raw, logging.INFO)


def setup_logging(level: Optional[str] = None) -> logging.Logger:
    """Configure root logging for console (and optional file)."""
    log_level = resolve_level(level)
    root = logging.getLogger()
    root.handlers.clear()
    root.setLevel(log_level)

    formatter = logging.Formatter(DEFAULT_FORMAT, datefmt=DEFAULT_DATEFMT)
    if sys.stderr is not None:
        stream = logging.StreamHandler(sys.stderr)
        stream.setFormatter(formatter)
        stream.setLevel(log_level)
        root.addHandler(stream)

    log_file = (os.environ.get("XSXK_LOG_FILE") or "").strip()
    if log_file:
        file_handler = logging.FileHandler(log_file, encoding="utf-8")
        file_handler.setFormatter(formatter)
        file_handler.setLevel(log_level)
        root.addHandler(file_handler)

    logging.getLogger("urllib3").setLevel(logging.WARNING)
    logging.getLogger("waitress").setLevel(max(log_level, logging.INFO))
    logging.getLogger("waitress.queue").setLevel(logging.WARNING)

    logger = logging.getLogger("xsxk")
    logger.debug(
        "logging ready level=%s file=%s",
        logging.getLevelName(log_level),
        log_file or "-",
    )
    return logger


def access_log_enabled() -> bool:
    raw = (os.environ.get("XSXK_ACCESS_LOG") or "1").strip().lower()
    return raw not in {"0", "false", "no", "off"}


def should_log_access(method: str, path: str, status_code: int) -> bool:
    if not access_log_enabled():
        return False
    if status_code >= 400:
        return True
    if method.upper() != "GET":
        return True
    return path not in NOISY_GET_PATHS


def redact(value: object, keep: int = 4) -> str:
    text = str(value or "")
    if not text:
        return "-"
    if len(text) <= keep * 2:
        return "***"
    return f"{text[:keep]}…{text[-keep:]}"
