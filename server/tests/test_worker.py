"""One test through a real Celery worker and Redis protocol.

It proves the parts are connected. The automated checks use a real Redis
(TEST_REDIS_URL). Without one, an in-memory stand-in is started.
"""

import os
import subprocess
import sys
from datetime import timedelta
from threading import Thread
from time import monotonic, sleep

import pytest
from celery import Celery
from celery.contrib.testing.worker import start_worker
from django.conf import settings as django_settings
from django.core import mail
from django.utils import timezone

from billing import services
from billing.models import Email
from config.celery import app

from .conftest import Business


@pytest.fixture
def redis_url():
    if url := os.environ.get("TEST_REDIS_URL"):
        yield url
        return
    from fakeredis import TcpFakeServer

    server = TcpFakeServer(("127.0.0.1", 0), server_type="redis")
    server.daemon_threads = (
        True  # Otherwise closing waits for idle connections for ever.
    )
    server.block_on_close = False
    Thread(target=server.serve_forever, daemon=True).start()
    yield f"redis://127.0.0.1:{server.server_address[1]}/0"
    server.shutdown()
    server.server_close()


@pytest.mark.django_db(transaction=True)
def test_scheduled_jobs_run_in_a_worker(redis_url):
    app.loader.import_default_modules()
    # A second app with the same tasks, so the shared one keeps its
    # settings.
    test_app = Celery("test", broker=redis_url, set_as_current=False)
    test_app.conf.update(task_ignore_result=True, task_acks_late=True)
    shop = Business("shop")
    # Issued 40 days ago: a second invoice is due, and the first is 26
    # days late.
    issued = timezone.localdate() - timedelta(days=40)
    services.start_subscription(
        customer=shop.customer, plan=shop.plan, actor=shop.owner, today=issued
    )

    with start_worker(
        test_app, pool="solo", perform_ping_check=False, shutdown_timeout=20
    ):
        for name in ("renew", "remind", "send"):
            test_app.send_task(
                django_settings.CELERY_BEAT_SCHEDULE[name]["task"]
            )
        deadline = monotonic() + 20
        while (
            Email.objects.filter(status="sent").count() < 3
            and monotonic() < deadline
        ):
            sleep(0.1)
    subjects = sorted(
        message.subject.split(" from")[0] for message in mail.outbox
    )
    assert subjects == [
        "Invoice INV-00001",
        "Invoice INV-00002",
        "Reminder: invoice INV-00001",
    ]


def test_every_scheduled_task_exists():
    app.loader.import_default_modules()
    assert {
        job["task"] for job in django_settings.CELERY_BEAT_SCHEDULE.values()
    } <= set(app.tasks)


def test_starting_from_another_folder_loads_our_own_code(tmp_path):
    (tmp_path / "accounts").mkdir()
    (tmp_path / "accounts" / "__init__.py").write_text(
        "raise ImportError('the wrong package')"
    )
    manage = django_settings.BASE_DIR / "manage.py"
    subprocess.run(  # noqa: S603
        [sys.executable, manage, "check"],
        cwd=tmp_path,
        check=True,
        capture_output=True,
    )
