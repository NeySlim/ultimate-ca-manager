"""Tests for services/kerberos/negotiate_auth.py's negotiated_protocol
enforcement.

Both 'authenticated' return points in authenticate_negotiate justify
accepting on nothing more than "this acceptor was only ever configured
with a Kerberos keytab, so there's no weaker mechanism to downgrade to" --
_is_kerberos_negotiated turns that assumption into an enforced check
instead. No Flask app/DB needed: get_spn() and _new_acceptor() are
monkeypatched, and everything else here is pure.
"""
import base64
import builtins
import sys
import types

import pytest

from services.kerberos import negotiate_auth


class _FakeServer:
    def __init__(self, *, complete, client_principal, negotiated_protocol, out_token=b'out-token'):
        self.complete = complete
        self.client_principal = client_principal
        self.negotiated_protocol = negotiated_protocol
        self._out_token = out_token

    def step(self, token):
        return self._out_token


@pytest.fixture(autouse=True)
def _configured(monkeypatch):
    monkeypatch.setattr(negotiate_auth, 'get_spn', lambda: 'HTTP/ucm.example.test@EXAMPLE.TEST')
    negotiate_auth._pending_contexts.clear()
    yield
    negotiate_auth._pending_contexts.clear()


def _authenticate(monkeypatch, fake_server):
    monkeypatch.setattr(negotiate_auth, '_new_acceptor', lambda hostname, service: fake_server)
    token_b64 = base64.b64encode(b'token-bytes').decode()
    return negotiate_auth.authenticate_negotiate(f'Negotiate {token_b64}', '10.0.0.1')


def test_mic_bypass_accepts_kerberos(monkeypatch):
    server = _FakeServer(complete=False, client_principal='alice@EXAMPLE.TEST', negotiated_protocol='kerberos')
    result = _authenticate(monkeypatch, server)
    assert result.status == 'authenticated'
    assert result.client_principal == 'alice@EXAMPLE.TEST'


def test_mic_bypass_rejects_non_kerberos(monkeypatch):
    """The whole point of the early-accept branch is 'no weaker mechanism
    to downgrade to' -- if pyspnego ever reports anything but kerberos here,
    that premise is false and acceptance must not happen."""
    server = _FakeServer(complete=False, client_principal='alice', negotiated_protocol='ntlm')
    result = _authenticate(monkeypatch, server)
    assert result.status == 'failed'


def test_full_completion_accepts_kerberos(monkeypatch):
    server = _FakeServer(complete=True, client_principal='WIN11$@EXAMPLE.TEST', negotiated_protocol='kerberos')
    result = _authenticate(monkeypatch, server)
    assert result.status == 'authenticated'
    assert result.client_principal == 'WIN11$@EXAMPLE.TEST'


def test_full_completion_rejects_non_kerberos(monkeypatch):
    server = _FakeServer(complete=True, client_principal='WIN11$@EXAMPLE.TEST', negotiated_protocol='ntlm')
    result = _authenticate(monkeypatch, server)
    assert result.status == 'failed'


def test_full_completion_rejects_unresolved_protocol(monkeypatch):
    """negotiated_protocol is None until pyspnego resolves a mechanism --
    an 'authenticated' context should never actually reach this state, but
    if it somehow did, treat it the same as any other non-kerberos result."""
    server = _FakeServer(complete=True, client_principal='alice@EXAMPLE.TEST', negotiated_protocol=None)
    result = _authenticate(monkeypatch, server)
    assert result.status == 'failed'


def test_is_library_available_requires_gssapi_not_just_spnego(monkeypatch):
    """Regression for GH #229: the base ``spnego`` package is importable
    even without GSSAPI (it's pulled in transitively by requests-ntlm, so
    ``import spnego`` alone proves nothing about Kerberos actually working).
    If ``gssapi`` isn't importable, this must report unavailable rather than
    let a caller advertise/attempt Kerberos that's guaranteed to fail."""
    negotiate_auth.is_library_available.cache_clear()
    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == 'gssapi':
            raise ImportError("No module named 'gssapi'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, '__import__', fake_import)
    try:
        assert negotiate_auth.is_library_available() is False
    finally:
        negotiate_auth.is_library_available.cache_clear()


# What pyspnego 0.12.4 (spnego/_gss.py) imports from gssapi.raw before it enables its GSSAPI proxy
_GSSAPI_RAW_NAMES = ('ChannelBindings', 'GSSError', 'inquire_sec_context_by_oid', 'set_cred_option')


def _stub_gssapi(monkeypatch, raw_missing=()):
    gssapi, raw, exceptions = (types.ModuleType(n) for n in ('gssapi', 'gssapi.raw', 'gssapi.raw.exceptions'))
    for name in _GSSAPI_RAW_NAMES:
        if name not in raw_missing:
            setattr(raw, name, object())
    raw.exceptions, gssapi.raw = exceptions, raw
    for module in (gssapi, raw, exceptions):
        monkeypatch.setitem(sys.modules, module.__name__, module)


def _library_with(monkeypatch, raw_missing=(), **modules):
    """is_library_available() with each named module importable (a stub) or missing (None)."""
    for name, present in modules.items():
        if name == 'gssapi' and present:
            _stub_gssapi(monkeypatch, raw_missing)
        else:
            monkeypatch.setitem(sys.modules, name, types.ModuleType(name) if present else None)
    negotiate_auth.is_library_available.cache_clear()
    try:
        return negotiate_auth.is_library_available()
    finally:
        negotiate_auth.is_library_available.cache_clear()


def test_is_library_available_requires_krb5_as_pyspnego_does(monkeypatch):
    """gssapi without the krb5 package: pyspnego's GSSAPI proxy fails every request
    ('No module named krb5'), so the library must read as missing."""
    assert _library_with(monkeypatch, gssapi=True, krb5=False) is False


def test_is_library_available_with_gssapi_and_krb5(monkeypatch):
    assert _library_with(monkeypatch, gssapi=True, krb5=True) is True


@pytest.mark.parametrize('name', _GSSAPI_RAW_NAMES)
def test_is_library_available_requires_what_pyspnego_imports_from_gssapi_raw(monkeypatch, name):
    """A gssapi build without one of these (set_cred_option is an extension some builds lack) leaves
    pyspnego's GSSAPI proxy disabled: the library must read as missing."""
    assert _library_with(monkeypatch, gssapi=True, krb5=True, raw_missing=(name,)) is False
