"""DRF exception handler — keep error shapes stable for the client."""

from __future__ import annotations

from rest_framework.response import Response
from rest_framework.views import exception_handler


def tradeos_exception_handler(exc, context):
    response = exception_handler(exc, context)
    if response is None:
        return None
    # Preserve DRF field-error and detail shapes from the API spec.
    return response


def error_response(detail: str, status: int = 400) -> Response:
    return Response({"detail": detail}, status=status)
