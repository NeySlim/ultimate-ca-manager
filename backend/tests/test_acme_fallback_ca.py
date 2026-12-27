"""With no ACME CA chosen, the orders are signed by the first CA able to that is neither a root nor hidden
from the issuance pickers (CA/Browser Forum BR 6.1.7: a root key signs no subscriber certificate); without
one, by the first CA able to sign, so that an instance with a lone root still issues."""
import base64
import logging
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from models import CA, SystemConfig, db
from services.acme.acme_service import AcmeService
from tests.test_acme_issuing_ca_unusable import _domain, _finalize, _issuer_refid, _set_default, default_setting  # noqa: F401

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')


@pytest.fixture
def alone(app, default_setting):  # noqa: F811
    """No CA chosen, and those of the other files out of the way."""
    with app.app_context():
        others = [c.id for c in CA.query.filter(CA.offline.isnot(True))]
        CA.query.filter(CA.id.in_(others)).update({CA.offline: True}, synchronize_session=False)
        _set_default('')
    yield
    with app.app_context():
        CA.query.filter(CA.id.in_(others)).update({CA.offline: False}, synchronize_session=False)
        db.session.commit()


@pytest.fixture
def pki(alone, create_ca):
    """(root, first intermediate, second intermediate), in the order of their ids."""
    tag = uuid.uuid4().hex[:6]
    root = create_ca(cn=f'Fallback root {tag}')['id']
    return (root, *(create_ca(cn=f'Fallback issuing {n} {tag}', type='intermediate', parentCAId=root)['id']
                    for n in (1, 2)))


def _change(ca_id, **columns):
    for name, value in columns.items():
        setattr(db.session.get(CA, ca_id), name, value)
    db.session.commit()


def _signed_again(ca, not_before, not_after, issuer=None, extensions=(), key=None):
    """The stored certificate of *ca*, same name and key, with other dates, extensions or another issuer."""
    own = x509.load_pem_x509_certificate(base64.b64decode(ca.crt))
    crt = (x509.CertificateBuilder().subject_name(own.subject).issuer_name(issuer or own.issuer)
           .public_key(own.public_key()).serial_number(x509.random_serial_number())
           .not_valid_before(not_before).not_valid_after(not_after)
           .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True))
    for extension in extensions:
        crt = crt.add_extension(extension, critical=False)
    crt = crt.sign(key or ec.generate_private_key(ec.SECP256R1()), hashes.SHA256())
    return base64.b64encode(crt.public_bytes(serialization.Encoding.PEM)).decode()


def _signer():
    ca = AcmeService()._select_signing_ca(None, warn=False)
    return ca and ca.id


def test_an_order_is_signed_by_the_intermediate_and_the_journal_says_so(app, monkeypatch, pki, caplog):
    root, issuing, _second = pki
    with app.app_context():
        with caplog.at_level(logging.WARNING):
            success, error, _service, order = _finalize(monkeypatch, _domain())
        assert success, error
        assert _issuer_refid(order) == db.session.get(CA, issuing).refid
        lines = [r.getMessage() for r in caplog.records if 'no issuing CA configured' in r.getMessage()]
        assert lines and all(f'CA {issuing} ' in line for line in lines)


def test_a_lone_root_still_signs(app, monkeypatch, alone, create_ca):
    root = create_ca(cn=f'Lone root {uuid.uuid4().hex[:6]}')['id']
    with app.app_context():
        success, error, _service, order = _finalize(monkeypatch, _domain())
        assert success, error
        assert _issuer_refid(order) == db.session.get(CA, root).refid


def test_a_ca_hidden_from_the_pickers_is_passed_over(app, pki):
    _root, issuing, second = pki
    with app.app_context():
        _change(issuing, issuance_hidden=True)
        assert _signer() == second


def test_with_only_hidden_intermediates_the_first_able_signs_as_before(app, pki):
    root, issuing, second = pki
    with app.app_context():
        for ca_id in (issuing, second):
            _change(ca_id, issuance_hidden=True)
        assert _signer() == root


@pytest.mark.parametrize('columns', [{'offline': True}, {'prv': None}, {'revoked': True}])
def test_an_intermediate_unable_to_sign_is_no_choice(app, pki, columns):
    _root, issuing, second = pki
    with app.app_context():
        _change(issuing, **columns)
        assert _signer() == second


@pytest.mark.parametrize('days', [(-30, -1), (1, 30)])
def test_an_intermediate_out_of_its_validity_never_replaces_a_root_that_signs(app, pki, days):
    """Its orders would all fail, where the root signed them until now."""
    root, issuing, second = pki
    now = datetime.now(timezone.utc)
    with app.app_context():
        for ca_id in (issuing, second):
            _change(ca_id, crt=_signed_again(db.session.get(CA, ca_id), *(now + timedelta(days=d) for d in days)))
        assert _signer() == root


def _limited(root_id, ca_id, extension):
    """The intermediate reissued by its root with *extension*."""
    from utils.key_codec import load_pem_bytes
    now = datetime.now(timezone.utc)
    key = serialization.load_pem_private_key(load_pem_bytes(db.session.get(CA, root_id).prv, context='test'), None)
    return _signed_again(db.session.get(CA, ca_id), now - timedelta(days=1), now + timedelta(days=900),
                         extensions=[extension], key=key)


LIMITS = {
    'cabf': None,
    'constraints': x509.NameConstraints([x509.DNSName('internal.test')], None),
    'exclusion': x509.NameConstraints(None, [x509.DNSName('example.com')]),
    'eku': x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CLIENT_AUTH]),
}


@pytest.mark.parametrize('limit', LIMITS)
def test_an_intermediate_that_may_refuse_or_mis_sign_is_passed_over(app, monkeypatch, pki, limit):
    """The next intermediate signs, the root when all are limited: the orders it signed until now go on."""
    root, issuing, second = pki
    with app.app_context():
        for ca_id, signer in ((issuing, second), (second, root)):
            _change(ca_id, **({'cabf_mode': True} if limit == 'cabf' else {'crt': _limited(root, ca_id, LIMITS[limit])}))
            success, error, _service, order = _finalize(monkeypatch, _domain())
            assert success, error
            assert _issuer_refid(order) == db.session.get(CA, signer).refid


@pytest.mark.parametrize('limit', ['constraints', 'eku'])
def test_a_limit_above_the_intermediate_counts(app, pki, create_ca, limit):
    root, issuing, second = pki
    below = create_ca(cn=f'Below {uuid.uuid4().hex[:6]}', type='intermediate', parentCAId=issuing)['id']
    with app.app_context():
        _change(second, issuance_hidden=True)
        _change(issuing, crt=_limited(root, issuing, LIMITS[limit]))
        assert below and _signer() == root


def test_a_limit_of_the_root_binds_it_as_well(app, pki):
    root, issuing, _second = pki
    with app.app_context():
        _change(root, crt=_limited(root, root, LIMITS['constraints']))
        assert _signer() == issuing


@pytest.mark.parametrize('usage', [ExtendedKeyUsageOID.SERVER_AUTH, ExtendedKeyUsageOID.ANY_EXTENDED_KEY_USAGE])
def test_an_eku_that_covers_servers_is_no_limit(app, pki, usage):
    root, issuing, _second = pki
    with app.app_context():
        _change(issuing, crt=_limited(root, issuing, x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CLIENT_AUTH, usage])))
        assert _signer() == issuing


def test_the_cross_certificate_of_a_root_is_no_intermediate(app, alone, create_ca):
    """A second record of the root's key, signed by another root: the key stays a root's."""
    tag = uuid.uuid4().hex[:6]
    root = create_ca(cn=f'Crossed root {tag}')['id']
    now = datetime.now(timezone.utc)
    with app.app_context():
        row = db.session.get(CA, root)
        issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f'Outside root {tag}')])
        cross = CA(refid=str(uuid.uuid4()), descr=f'Cross {tag}', prv=row.prv, subject=row.subject,
                   crt=_signed_again(row, now - timedelta(days=1), now + timedelta(days=900), issuer),
                   issuer=issuer.rfc4514_string())
        db.session.add(cross)
        db.session.commit()
        assert not cross.is_root and _signer() == root
    issuing = create_ca(cn=f'Under the crossed root {tag}', type='intermediate', parentCAId=root)['id']
    with app.app_context():
        assert _signer() == issuing


@pytest.mark.parametrize('chosen', [0, 1])
def test_a_ca_that_was_chosen_is_never_replaced(app, monkeypatch, pki, chosen):
    """A root, or a hidden CA, that the administrator chose signs."""
    with app.app_context():
        refid = db.session.get(CA, pki[chosen]).refid
        _change(pki[chosen], issuance_hidden=True)
        _set_default(refid)
        success, error, _service, order = _finalize(monkeypatch, _domain())
        assert success, error
        assert _issuer_refid(order) == refid


def test_the_settings_name_the_ca_that_signs(app, auth_client, pki):
    root, issuing, second = pki
    asked = lambda: auth_client.get('/api/v2/acme/settings').get_json()['data']['signing_ca']['id']  # noqa: E731
    assert asked() == issuing
    with app.app_context():
        _change(issuing, issuance_hidden=True)
    assert asked() == second
    with app.app_context():
        _change(second, offline=True)
    assert asked() == root
    with app.app_context():
        assert SystemConfig.query.filter_by(key='acme.issuing_ca_id').one().value == ''


def test_an_intermediate_whose_extensions_do_not_read_is_passed_over(app, pki, monkeypatch):
    from services.acme.mixins import issuance
    root, issuing, second = pki

    class Unreadable:
        @property
        def extensions(self):
            raise x509.UnsupportedGeneralNameType('unsupported')
    assert issuance._limits_server_names(Unreadable()) is True
    real = issuance._limits_server_names
    with app.app_context():
        serial = x509.load_pem_x509_certificate(base64.b64decode(db.session.get(CA, issuing).crt)).serial_number
        monkeypatch.setattr(issuance, '_limits_server_names',
                            lambda c: real(Unreadable() if c.serial_number == serial else c))
        assert _signer() == second


def test_the_ca_table_is_read_once_and_only_for_a_chain(app, pki, monkeypatch, create_ca):
    from services.trust_store import constraints_mixin
    root, issuing, second = pki
    reads = []
    real = constraints_mixin.ca_certificates_by_subject
    monkeypatch.setattr(constraints_mixin, 'ca_certificates_by_subject', lambda: reads.append(1) or real())
    with app.app_context():
        for ca_id in (issuing, second):
            _change(ca_id, crt=_limited(root, ca_id, LIMITS['constraints']))
        assert _signer() == root and reads == []  # their own limits decide
        below = [_change(ca_id, crt=_limited(root, ca_id, x509.SubjectKeyIdentifier(b'1'))) for ca_id in (issuing, second)]
        assert below and _signer() == issuing and reads == [1]
    # Two below a limited one: each walks its chain in the same reading
    for parent in (issuing, second):
        create_ca(cn=f'Below {uuid.uuid4().hex[:6]}', type='intermediate', parentCAId=parent)
    with app.app_context():
        for ca_id in (issuing, second):
            _change(ca_id, crt=_limited(root, ca_id, LIMITS['constraints']))
        reads.clear()
        assert _signer() == root and reads == [1]
