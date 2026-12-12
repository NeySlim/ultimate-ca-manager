"""The default key is looked for in the whole registry (#500): the historical candidates first,
then RSA-4096 and EC-P521, then every other key UCM issues to a leaf on this build."""
import base64
import json
import uuid

import pytest
from cryptography import x509

import fips_mode
from models import Certificate, CertificatePolicy, db
from services.policy_service import PolicyViolation
from utils import issuance_defaults, key_algorithms

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates', 'drop_new_config_rows')


@pytest.fixture
def only(app):
    made = []

    def make(allowed, ca_id=None):
        with app.app_context():
            pol = CertificatePolicy(name=f'reg-{uuid.uuid4().hex[:8]}', policy_type='issuance',
                                    ca_id=ca_id, requires_approval=False, min_approvers=1,
                                    is_active=True, priority=100)
            pol.set_rules({'allowed_key_types': allowed})
            db.session.add(pol)
            db.session.commit()
            made.append(pol.id)
    yield make
    with app.app_context():
        CertificatePolicy.query.filter(CertificatePolicy.id.in_(made)).delete(synchronize_session=False)
        db.session.commit()


@pytest.fixture
def ca(create_ca):
    return create_ca(cn=f'Registry default CA {uuid.uuid4().hex[:6]}')


def _default(app, ca_id):
    with app.app_context():
        return issuance_defaults.default_issue_key_type(ca_id)


def _effective(auth_client, ca_id):
    r = auth_client.get('/api/v2/policies/effective', query_string={'ca_id': ca_id})
    assert r.status_code == 200, r.get_json()
    return r.get_json()['data']


def test_rsa_4096_alone_is_the_default_and_issues_a_4096_bit_key(app, auth_client, ca, only):
    only(['RSA-4096'], ca_id=ca['id'])
    assert _default(app, ca['id']) == 'RSA-4096'
    with app.app_context():
        assert issuance_defaults.default_issue_key_id(ca['id']) == '4096'
        assert issuance_defaults.default_rsa_key_size(ca['id']) == '4096'
    assert _effective(auth_client, ca['id'])['default_key_type'] == 'RSA-4096'
    r = auth_client.post('/api/v2/certificates', content_type='application/json', data=json.dumps(
        {'cn': 'rsa4096-default.example.test', 'ca_id': ca['id'], 'validity_days': 30}))
    assert r.status_code == 201, r.get_json()
    with app.app_context():
        row = db.session.get(Certificate, r.get_json()['data']['id'])
        raw = row.crt.encode() if isinstance(row.crt, str) else row.crt
        cert = x509.load_pem_x509_certificate(raw if raw.startswith(b'-----') else base64.b64decode(raw))
    assert cert.public_key().key_size == 4096


def test_ec_p521_alone_is_the_default(app, auth_client, ca, only):
    only(['EC-P521'], ca_id=ca['id'])
    assert _default(app, ca['id']) == 'EC-P521'
    assert _effective(auth_client, ca['id'])['default_key_type'] == 'EC-P521'


def test_a_brainpool_curve_alone_is_the_default_outside_fips(app, ca, only):
    only(['EC-BP384'], ca_id=ca['id'])
    assert _default(app, ca['id']) == 'EC-BP384'
    with app.app_context():
        assert issuance_defaults.default_issue_key_id(ca['id']) == 'brainpoolP384r1'


@pytest.mark.skipif(not key_algorithms.mldsa_supported(), reason='this build has no ML-DSA')
def test_ml_dsa_alone_is_the_default_when_this_build_has_it(app, auth_client, ca, only):
    only(['ML-DSA-65'], ca_id=ca['id'])
    assert _default(app, ca['id']) == 'ML-DSA-65'
    assert _effective(auth_client, ca['id'])['default_key_type'] == 'ML-DSA-65'


def test_ml_dsa_is_never_the_default_on_a_build_without_it(app, ca, only, monkeypatch):
    monkeypatch.setattr(key_algorithms, 'algorithms', lambda family=None: tuple(
        a for a in key_algorithms.ALGORITHMS if a.family != 'ML-DSA' and family in (None, a.family)))
    only(['ML-DSA-65'], ca_id=ca['id'])
    with pytest.raises(PolicyViolation, match='no default key type is allowed'):
        _default(app, ca['id'])


def test_eddsa_alone_is_never_a_leaf_default(app, ca, only):
    only(['ED25519', 'ED448'], ca_id=ca['id'])
    with pytest.raises(PolicyViolation, match='no default key type is allowed'):
        _default(app, ca['id'])


@pytest.mark.parametrize('allowed, expected', [
    (None, 'RSA-2048'),
    (['RSA-3072', 'EC-P256', 'RSA-4096'], 'RSA-3072'),
    (['EC-P256', 'RSA-4096', 'EC-P521'], 'EC-P256'),
    (['EC-P384', 'RSA-4096'], 'EC-P384'),
    (['EC-P521', 'RSA-4096', 'EC-BP256'], 'RSA-4096'),
    (['EC-BP256', 'EC-P521'], 'EC-P521'),
])
def test_the_historical_order_comes_first(app, ca, only, allowed, expected):
    if allowed:
        only(allowed, ca_id=ca['id'])
    assert _default(app, ca['id']) == expected


def test_conflicting_policies_fail_closed_with_a_bounded_message(app, auth_client, ca, only):
    only(['RSA-4096'], ca_id=ca['id'])
    only(['EC-P521'], ca_id=ca['id'])
    with pytest.raises(PolicyViolation) as exc:
        _default(app, ca['id'])
    message = str(exc.value)
    assert message.startswith('Policy violation: no default key type is allowed (')
    # One refusal per policy in conflict: each names its own allowed list
    assert message.count('Key type ') == 2
    assert '(allowed: RSA-4096)' in message and '(allowed: EC-P521)' in message
    assert 'other key types refused' in message
    data = _effective(auth_client, ca['id'])
    assert data['default_key_type'] is None and data['default_key_error'] == message


def test_fips_mode_never_chooses_a_key_it_refuses(app, ca, only, monkeypatch):
    only(['EC-BP256', 'ML-DSA-65', 'ED25519'], ca_id=ca['id'])
    assert _default(app, ca['id']) == 'EC-BP256'
    monkeypatch.setattr(fips_mode, 'enabled', lambda: True)
    monkeypatch.setattr(fips_mode, 'module_approves', lambda algorithm: False)
    with pytest.raises(PolicyViolation, match='no default key type is allowed'):
        _default(app, ca['id'])


@pytest.mark.skipif(not key_algorithms.mldsa_supported(), reason='this build has no ML-DSA')
def test_fips_mode_skips_to_the_first_key_its_module_approves(app, ca, only, monkeypatch):
    only(['EC-BP256', 'ML-DSA-65'], ca_id=ca['id'])
    assert _default(app, ca['id']) == 'EC-BP256'
    monkeypatch.setattr(fips_mode, 'enabled', lambda: True)
    monkeypatch.setattr(fips_mode, 'module_approves', lambda algorithm: algorithm == 'ML-DSA-65')
    assert _default(app, ca['id']) == 'ML-DSA-65'


def test_a_keyless_xcep_template_under_an_ml_dsa_default_asks_sha512(app, ca, only):
    """RFC 9882 §3.3: the request hash follows the key the template will really issue."""
    if not key_algorithms.mldsa_supported():
        pytest.skip('this build has no ML-DSA')
    from types import SimpleNamespace
    from services.xcep import policy_builder
    only(['ML-DSA-65'], ca_id=ca['id'])
    template = SimpleNamespace(id=None, name='keyless', key_type=None, digest='sha256')
    with app.app_context():
        assert policy_builder._request_hash(template, None, ca['id']) == ('2.16.840.1.101.3.4.2.3', 'sha512')


def _named(app, name, rules, ca_id):
    with app.app_context():
        pol = CertificatePolicy(name=name, policy_type='issuance', ca_id=ca_id, requires_approval=False,
                                min_approvers=1, is_active=True, priority=100)
        pol.set_rules(rules)
        db.session.add(pol)
        db.session.commit()
        return pol.id


def _drop(app, ids):
    with app.app_context():
        CertificatePolicy.query.filter(CertificatePolicy.id.in_(ids)).delete(synchronize_session=False)
        db.session.commit()


def test_a_policy_named_after_a_key_type_is_quoted_once(app, ca):
    ids = [_named(app, f'EC-P256 only {uuid.uuid4().hex[:6]}', {'allowed_key_types': ['bogus-key']}, ca['id'])]
    try:
        with pytest.raises(PolicyViolation) as exc:
            _default(app, ca['id'])
        assert str(exc.value).count('lists no known key type') == 1
    finally:
        _drop(app, ids)


def test_every_policy_in_conflict_is_named_before_any_repeats(app, ca):
    """A policy refusing each key for its own reason does not crowd out the other one."""
    first = f'dated {uuid.uuid4().hex[:6]}'
    second = f'unknown {uuid.uuid4().hex[:6]}'
    until = {label: f'2001-01-{1 + i:02d}' for i, label in enumerate(issuance_defaults._issue_key_candidates())}
    ids = [_named(app, first, {'key_type_issue_until': until}, ca['id']),
           _named(app, second, {'allowed_key_types': ['bogus-key']}, ca['id'])]
    try:
        with pytest.raises(PolicyViolation) as exc:
            _default(app, ca['id'])
        message = str(exc.value)
        assert f'"{first}"' in message and f'"{second}"' in message
    finally:
        _drop(app, ids)
