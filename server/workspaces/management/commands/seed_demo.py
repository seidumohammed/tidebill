from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from workspaces.demo import build_demo

PASSWORD = "tidebill-demo-2026"  # noqa: S105


class Command(BaseCommand):
    help = (
        "Create the demo workspace for local development. Safe to run again."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--fresh",
            action="store_true",
            help="Delete the demo and build it again.",
        )

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError(
                "This gives the demo accounts a public password, so it needs"
                " DEBUG on."
            )
        if build_demo(
            password=PASSWORD,
            rebuild_after=timedelta(0) if options["fresh"] else None,
        ):
            self.stdout.write(
                "Demo workspace created. The sign-in details are in the"
                " README."
            )
        else:
            self.stdout.write("The demo workspace already exists.")
