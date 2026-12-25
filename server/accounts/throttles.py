import hashlib

from rest_framework.throttling import SimpleRateThrottle


class EachAccountThrottle(SimpleRateThrottle):
    """Limit guesses at one account, wherever they come from.

    The host does not say reliably who each visitor is, so the other
    limits are shared by everyone. This one is not.
    """

    scope = "sign_in_account"

    def get_cache_key(self, request, view):
        data = request.data if isinstance(request.data, dict) else {}
        email = str(data.get("email", "")).strip().lower()
        return self.cache_format % {
            "scope": self.scope,
            "ident": hashlib.sha256(email.encode()).hexdigest(),
        }


class ConfirmThrottle(SimpleRateThrottle):
    """Limit guesses at the password of someone already signed in."""

    scope = "confirm"

    def get_cache_key(self, request, view):
        return self.cache_format % {
            "scope": self.scope,
            "ident": request.user.pk,
        }
