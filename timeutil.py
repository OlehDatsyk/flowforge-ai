"""Time helpers shared by the engine, services and models."""

from __future__ import annotations

import datetime as dt


def utcnow() -> dt.datetime:
    """Current UTC time as a naive datetime, the form the app stores.

    Replaces ``datetime.utcnow()``, which is deprecated since Python 3.12.
    """
    return dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
