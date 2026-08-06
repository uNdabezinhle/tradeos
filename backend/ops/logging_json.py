"""JSON log formatter — scrub sensitive query strings (WS tokens)."""

from __future__ import annotations

import json
import logging
import re
from datetime import UTC, datetime

_TOKEN_RE = re.compile(r"(token|password|secret|authorization)=([^&\s]+)", re.I)


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        msg = record.getMessage()
        msg = _TOKEN_RE.sub(r"\1=[REDACTED]", msg)
        payload = {
            "ts": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": msg,
        }
        if record.exc_info:
            payload["exc_info"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)
