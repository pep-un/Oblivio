import logging


class SafeDjangoFormatter(logging.Formatter):
    """Report framework failures without logging request paths or exception data."""

    def format(self, record):
        status = getattr(record, "status_code", None)
        suffix = f" status={status}" if isinstance(status, int) else ""
        return f"{record.levelname} {record.name}{suffix}"
