import os
import sys
from pathlib import Path

from celery import Celery

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
app = Celery("tidebill")
# Celery has just put the current folder first on Python's search path.
# Started from a folder that has its own "accounts" package, Django
# would load that one, so our folder goes back to the front.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()
