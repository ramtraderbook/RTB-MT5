"""Ephemeral authority scoped to one live driver's retry loop."""

from contextlib import contextmanager
from contextvars import ContextVar

_claims = ContextVar("professional_retry_claims", default=None)


@contextmanager
def retry_claim_scope():
    token = _claims.set({})
    try:
        yield
    finally:
        _claims.reset(token)


def remember_claim(conn, attempt_id, claim_token):
    claims = _claims.get()
    if claims is not None:
        claims[(conn, attempt_id)] = (claim_token, False)


def owned_claim(conn, attempt_id):
    claims = _claims.get()
    if claims is None:
        return None
    entry = claims.get((conn, attempt_id))
    return entry[0] if entry is not None and not entry[1] else None


def consume_claim(conn, attempt_id):
    claims = _claims.get()
    token = owned_claim(conn, attempt_id)
    if token is not None:
        claims[(conn, attempt_id)] = (token, True)
    return token
