"""Error alert emails: safe (no request data) and rate-limited."""
import logging
import time

from django.utils.log import AdminEmailHandler


class SafeAdminEmailHandler(AdminEmailHandler):
    """
    Emails the error and its traceback, but never the request itself, so form
    data such as passwords or personal details cannot leak into an email.
    """

    def emit(self, record):
        record.request = None
        super().emit(record)


class ThrottleFilter(logging.Filter):
    """Let at most `limit` records through per `window` seconds (protects the daily email limit)."""

    def __init__(self, limit=10, window=3600):
        super().__init__()
        self.limit = limit
        self.window = window
        self._stamps = []

    def filter(self, record):
        now = time.monotonic()
        self._stamps = [t for t in self._stamps if now - t < self.window]
        if len(self._stamps) >= self.limit:
            return False
        self._stamps.append(now)
        return True
