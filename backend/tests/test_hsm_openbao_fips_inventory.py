"""In FIPS mode, the Transit keys listed are those of the types FIPS approves: every other one is left
out, a type UCM does not know included, whatever the loaded module approves."""
import pytest

import fips_mode
from services.hsm.openbao_provider import OpenBaoProvider

APPROVED = ['rsa-2048', 'rsa-3072', 'rsa-4096', 'ecdsa-p256', 'ecdsa-p384', 'ecdsa-p521', 'aes128-gcm96',
            'aes256-gcm96', 'hmac', 'aes128-cmac', 'aes192-cmac', 'aes256-cmac']
REFUSED = ['chacha20-poly1305', 'xchacha20-poly1305', 'ed25519', 'mldsa-44', 'mldsa-65', 'mldsa-87', 'ml-dsa',
           'slh-dsa', 'hybrid', 'a-type-added-later']


def _listed(monkeypatch):
    """The types a Transit engine holding one key of each gives, no key pair with its public half."""
    provider = object.__new__(OpenBaoProvider)
    monkeypatch.setattr(provider, '_api', lambda method, path, **k: {'data': (
        {'keys': APPROVED + REFUSED} if method == 'LIST' else {'type': path.removeprefix('keys/'), 'keys': {}})},
        raising=False)
    names = [key.key_identifier for key in provider.list_keys()]
    assert provider.list_errors == []
    return names


def test_fips_mode_lists_the_approved_types_only(monkeypatch):
    monkeypatch.setattr(fips_mode, 'enabled', lambda: True)
    assert _listed(monkeypatch) == APPROVED


def test_every_type_is_listed_outside_fips_mode(monkeypatch):
    monkeypatch.setattr(fips_mode, 'enabled', lambda: False)
    assert _listed(monkeypatch) == APPROVED + REFUSED
