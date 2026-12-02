"""The Microsoft CA Kerberos sign-in on the real system GSSAPI (MIT krb5), without a KDC.

The realm's KDC is a closed local port: acquiring from a keytab fails at once, and the
signature answers 400 with MIT's own words instead of the 500 a swallowed error became.
"""
import json

import pytest

from tests.keytab_support import keytab
from tests.optional_backends import needs
from tests.test_msca_kerberos_failure import _connection, _csr, ca  # noqa: F401 - fixture
from tests.conftest import get_json

try:
    import gssapi  # noqa: F401
    HAS_GSSAPI = True
except ImportError:
    HAS_GSSAPI = False

pytestmark = [needs('gssapi', HAS_GSSAPI, reason='needs pyspnego[kerberos]'),
              pytest.mark.usefixtures('drop_new_cas_and_certificates')]

KRB5_CONF = """[libdefaults]
  default_realm = ONE.TEST
  dns_lookup_kdc = false
  dns_lookup_realm = false
  dns_canonicalize_hostname = false
  rdns = false
[realms]
  ONE.TEST = {
    kdc = 127.0.0.1:9
  }
"""


@pytest.fixture
def realm(monkeypatch, tmp_path):
    conf = tmp_path / 'krb5.conf'
    conf.write_text(KRB5_CONF)
    monkeypatch.setenv('KRB5_CONFIG', str(conf))
    monkeypatch.delenv('KRB5_CLIENT_KTNAME', raising=False)
    path = tmp_path / 'svc.keytab'
    path.write_bytes(keytab('svc@ONE.TEST'))
    from services.msca import kerberos
    monkeypatch.setattr(kerberos, '_HELD', {})
    return str(path)


def _set(app, msca_id, principal, path):
    from models import db
    from models.msca import MicrosoftCA
    with app.app_context():
        row = db.session.get(MicrosoftCA, msca_id)
        row.kerberos_principal, row.kerberos_keytab_path = principal, path
        db.session.commit()


def _sign(client, msca_id, csr_id):
    return client.post(f'/api/v2/microsoft-cas/{msca_id}/sign/{csr_id}', data=json.dumps({'template': 'WebServer'}),
                       content_type='application/json')


def test_an_unreachable_kdc_is_a_400_naming_it(app, auth_client, ca, realm):  # noqa: F811
    msca_id = _connection(app, 'gss-kdc.test.local', realm)
    _set(app, msca_id, 'svc@ONE.TEST', realm)
    r = _sign(auth_client, msca_id, _csr(app, 'gss-kdc-csr.test.local'))
    assert r.status_code == 400, r.data
    assert "Cannot contact any KDC for realm 'ONE.TEST'" in get_json(r)['message']


def test_a_principal_absent_from_the_keytab_is_a_400_naming_it(app, auth_client, ca, realm):  # noqa: F811
    msca_id = _connection(app, 'gss-absent.test.local', realm)
    _set(app, msca_id, 'absent@ONE.TEST', realm)
    r = _sign(auth_client, msca_id, _csr(app, 'gss-absent-csr.test.local'))
    assert r.status_code == 400, r.data
    assert f'the keytab {realm} holds no key for absent@ONE.TEST' in get_json(r)['message']


def test_an_in_memory_cache_is_destroyed_without_error(realm):
    from services.msca.kerberos import _destroy_ccache
    _destroy_ccache('MEMORY:ucm-msca-test-1')


def test_fips_mode_judges_the_kerberos_library_this_process_loaded():
    """Debian builds libk5crypto with its own cryptography (no libcrypto): FIPS mode refuses it.
    The library judged is the one python-gssapi's extension reaches through libgssapi_krb5."""
    import os
    from services.msca.kerberos import _loaded_k5crypto, fips_crypto_problem
    from utils.elf_needed import dynamic_names, needed_libraries
    path, problem = _loaded_k5crypto()
    assert problem is None and os.path.isfile(path), problem
    assert dynamic_names(path)[0].startswith('libk5crypto.so')
    on_openssl = any(name.startswith('libcrypto.so') for name in needed_libraries(path))
    assert (fips_crypto_problem() is None) is on_openssl
    if os.path.exists('/etc/debian_version'):
        assert fips_crypto_problem() == f'{path} does its own cryptography, outside the FIPS module'
    elif on_openssl:
        # outside FIPS mode, the MIT vector is computed and KRB5KDF is left unjudged
        from services.msca.kerberos import FipsVerdict, fips_verdict
        assert fips_verdict() == FipsVerdict(None, 'unjudged')


def _reached_sonames():
    from services.msca.kerberos import _loaded_libraries
    libraries, problem = _loaded_libraries()
    assert problem is None, problem
    return libraries['libk5crypto'][1], libraries['libkrb5'][1]


def test_the_loaded_kerberos_library_computes_mit_s_aes256_vector():
    """krb5_c_make_checksum of MIT's t_cksums.c vector through ctypes: the success and the value
    prove the krb5_keyblock, krb5_data and krb5_checksum layouts and the Kc derivation (RFC 3961)."""
    from services.msca.kerberos import _derivation_problem
    assert _derivation_problem(*_reached_sonames()) is None


def test_a_wrong_key_or_checksum_type_is_a_derivation_problem():
    from services.msca.kerberos import _MIT_VECTOR, _NO_AD_KEYS, _derivation_problem
    cksumtype, enctype, usage, key, data, expected = _MIT_VECTOR
    wrong_key = (cksumtype, enctype, usage, bytes([key[0] ^ 1]) + key[1:], data, expected)
    assert _derivation_problem(*_reached_sonames(), vector=wrong_key) == (
        f'{_NO_AD_KEYS}its checksum of a known test vector is wrong')
    # hmac-sha1-96-aes128 under an aes256 key: MIT's own error is given
    aes128 = (15, enctype, usage, key, data, expected)
    problem = _derivation_problem(*_reached_sonames(), vector=aes128)
    assert problem.startswith(f'{_NO_AD_KEYS}KRB5KDF (RFC 3961) is not reachable (') and '(error' not in problem


def test_the_fips_image_check_reads_the_verdict_of_the_library_loaded():
    """scripts/ci/kerberos-fips-verdict.py as check-fips-image.sh runs it, outside FIPS mode here."""
    import os
    import subprocess
    import sys
    from services.msca.kerberos import fips_crypto_problem
    backend = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env = {k: v for k, v in os.environ.items() if k != 'UCM_FIPS'}
    with open(os.path.join(backend, '..', 'scripts', 'ci', 'kerberos-fips-verdict.py'), 'rb') as script:
        run = subprocess.run([sys.executable, '-'], stdin=script, cwd=backend, env=env,
                             capture_output=True, text=True, timeout=120)
    assert run.returncode == 0, run.stderr
    assert run.stdout.splitlines() == ['fips_mode: False', f'problem: {fips_crypto_problem()}']
