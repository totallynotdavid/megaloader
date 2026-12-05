import json
import logging


# Attributes every LogRecord has. Any other attribute came from `extra=`.
_RECORD_ATTRIBUTES = frozenset(
    logging.LogRecord("", 0, "", 0, "", (), None).__dict__
) | {"message", "asctime"}


class JSONFormatter(logging.Formatter):
    """One JSON object per record, with every `extra=` field at the top level."""

    def format(self, record: logging.LogRecord) -> str:
        log_data: dict[str, object] = {
            "timestamp": self.formatTime(record),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info:
            log_data["exception"] = self.formatException(record.exc_info)
        for key, value in record.__dict__.items():
            if key not in _RECORD_ATTRIBUTES and key not in log_data:
                log_data[key] = value

        # json.dumps escapes newlines, so a field cannot forge a log line.
        return json.dumps(log_data, default=str)


class EscapingFormatter(logging.Formatter):
    """Prevents log injection by escaping newlines in the final formatted string."""

    def format(self, record: logging.LogRecord) -> str:
        s = super().format(record)
        return s.replace("\r\n", r"\n").replace("\r", r"\n").replace("\n", r"\n")
