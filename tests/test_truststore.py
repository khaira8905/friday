"""HTTPS calls use the Windows certificate store (truststore) and verification stays on."""
from __future__ import annotations

import ssl

import friday


def test_truststore_is_injected():
    assert friday.TRUSTSTORE is True
    ctx = ssl.create_default_context()
    assert type(ctx).__module__.startswith("truststore")


def test_verification_is_never_disabled():
    ctx = ssl.create_default_context()
    assert ctx.verify_mode == ssl.CERT_REQUIRED and ctx.check_hostname is True
