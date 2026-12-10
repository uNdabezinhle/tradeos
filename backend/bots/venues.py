"""Build venue adapters for a user, including venues whose data needs their keys."""

from __future__ import annotations

from typing import Any

from brokers import registry


def credential_kwargs(user_id, venue: str) -> dict[str, Any]:
    """Decrypted latest credential for (user, venue) as adapter kwargs, or {}."""
    from accounts.crypto import decrypt_credentials
    from accounts.models import VenueCredential

    if user_id is None:
        return {}
    cred = (
        VenueCredential.objects.filter(user_id=user_id, venue=venue.lower())
        .order_by("-created_at")
        .first()
    )
    if cred is None:
        return {}
    secrets = decrypt_credentials(bytes(cred.ciphertext))
    return {
        "api_key": secrets["api_key"],
        "api_secret": secrets["api_secret"],
        "extra": secrets.get("extra") or {},
    }


def data_adapter(venue: str, owner_id=None, mode: str = "shadow"):
    """Shadow/simulated adapter. MetaTrader has no public feed, so its prices
    come through the owner's own MetaApi connection (read-only keys are fine),
    falling back to the server's METAAPI_* settings."""
    from brokers.markets import CREDENTIAL_DATA_VENUES

    if mode != "simulated" and venue in CREDENTIAL_DATA_VENUES:
        return registry.build_adapter(venue, mode, **credential_kwargs(owner_id, venue))
    return registry.build_adapter(venue, mode)
