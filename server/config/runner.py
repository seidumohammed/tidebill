"""Scheduled jobs for a server without Redis or a Celery worker.

One thread inside the web process sends each email as soon as it is
saved, tries failed ones again when they are due, and runs the billing
jobs every hour. The jobs find their work in the database, so it does
no harm if a second process does the same.

It sleeps until the next known email is due. Asking the database every
few seconds would keep a free one awake all day.
"""

import logging
import threading
import time

from django.core.management import call_command
from django.db import connections

logger = logging.getLogger(__name__)
HOUR = 60 * 60
_wake = threading.Event()
_started = threading.Lock()


def wake():
    """An email is waiting. Safe to call when nothing is listening."""
    _wake.set()


def start():
    if _started.acquire(blocking=False):  # Once in each process.
        threading.Thread(target=_run, name="jobs", daemon=True).start()


def _run():
    hourly = time.monotonic() + HOUR  # They also run at every start.
    while True:
        # Cleared before looking, so an email saved while this works
        # makes it look again.
        _wake.clear()
        if time.monotonic() >= hourly:
            hourly = time.monotonic() + HOUR
            pause = run_once(everything=True)
        else:
            pause = run_once()
        _wake.wait(min(pause, max(1, hourly - time.monotonic())))


def run_once(*, everything=False):
    """Do what is due. Returns how many seconds nothing else will be."""
    from billing.emails import seconds_until_next, send_due_emails

    try:
        if everything:
            call_command("run_billing")
        else:
            send_due_emails()
        return seconds_until_next(at_most=HOUR)
    except Exception:
        # One bad hour must not end the thread.
        logger.exception("The scheduled jobs did not finish.")
        return 60
    finally:
        connections.close_all()
