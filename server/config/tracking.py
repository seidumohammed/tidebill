"""Error tracking with Sentry.

Reports say what broke and where, and never who was affected.
"""

import re

import sentry_sdk

REMOVED = "[removed]"
PRIVATE = [
    # Anyone holding one of these links can use it.
    (re.compile(r"/(pay|invite|invitations)/[^/\s?\"']+"), rf"/\1/{REMOVED}"),
    (re.compile(r"tbk_[\w-]+|sk_(?:test|live)_\w+"), REMOVED),
    # Database errors repeat the email they refused.
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), REMOVED),
]


def without_private_data(value):
    """Clean every piece of text in a report, however deep."""
    if isinstance(value, str):
        for pattern, replacement in PRIVATE:
            value = pattern.sub(replacement, value)
        return value
    if isinstance(value, dict):
        return {key: without_private_data(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [without_private_data(item) for item in value]
    return value


OFF = {"mode": "off"}
# The library collects all of these unless told not to.
COLLECT = {
    "user_info": False,
    "cookies": OFF,
    "http_headers": {"request": OFF},
    "http_bodies": [],
    "url_query_params": OFF,
    "database_query_data": False,
    "queues": False,
    # Variables in a failed function can hold a password.
    "stack_frame_variables": False,
}


def start_tracking(dsn, *, environment, **options):
    sentry_sdk.init(
        dsn=dsn,
        environment=environment,
        data_collection=COLLECT,
        before_send=lambda event, hint: without_private_data(event),
        before_breadcrumb=lambda crumb, hint: without_private_data(crumb),
        **options,
    )
