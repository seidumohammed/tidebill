from rest_framework.exceptions import APIException


class ConflictError(APIException):
    """The request is well formed but not allowed right now."""

    status_code = 409
    default_code = "conflict"
