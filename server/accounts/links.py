"""Links that prove who owns an email address.

Sign-up starts with an email address alone, and the account is made
only after the link sent there is opened. So nobody can hold an account
in someone else's name, and there are no half-made accounts to clear.

The secret part comes after "#" in the address. Browsers never send
that part to a server, so it stays out of logs.
"""

from django.conf import settings
from django.contrib.auth.tokens import default_token_generator
from django.core import signing

from .models import User

SIGN_UP_LASTS = 60 * 60 * 24
_SALT = "accounts.sign-up"


def sign_up_url(email):
    return f"{settings.SITE_URL}/finish#{signing.dumps(email, salt=_SALT)}"


def email_from_sign_up(token):
    """The address the link was sent to, or None."""
    try:
        return signing.loads(token, salt=_SALT, max_age=SIGN_UP_LASTS)
    except signing.BadSignature:  # Expired links raise this too.
        return None


def reset_url(user):
    token = default_token_generator.make_token(user)
    return f"{settings.SITE_URL}/reset#{user.pk}.{token}"


def user_from_reset(token):
    """The account, or None.

    The link stops working after an hour, and as soon as the password
    or email changes or the person signs in.
    """
    pk, _, secret = token.partition(".")
    if not pk.isascii() or not pk.isdigit() or len(pk) > 18:
        return None
    user = User.objects.filter(pk=pk, is_active=True).first()
    if user and default_token_generator.check_token(user, secret):
        return user
    return None
