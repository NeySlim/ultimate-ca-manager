"""ACME renewals a policy lets through without approval (#514), and everything that keeps one held."""
import base64
import contextlib
import json
import uuid
from datetime import timedelta

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from models import CA, AuditLog, Certificate, SystemConfig, db
from models.acme_models import AcmeAccount, AcmeEabCredential, AcmeEabIssuance, AcmeLocalDomain, AcmeOrder
from models.certificate_template import CertificateTemplate
from models.policy import CertificatePolicy
from models.revoked_serial import RevokedSerial
from services import protocol_approval
from services.acme import ari, renewal_exemption
from services.acme.acme_service import AcmeService
from services.protocol_approval import request_data
from tests.protocol_approval_support import approval_policy, approve, requests_of
from tests.test_acme_server_rfc_conformance import BASE, _b64u, _new_account, _ready_order, _signed
from tests.test_protocol_approval_acme import _ACCOUNTS, acme_ca  # noqa: F401 - the CA of an ACME domain
from utils.datetime_utils import utc_now
from utils.leaf_key_usage import no_key_usage_bits

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')

OPTION = 'acme_renewal_without_approval'
DAY = timedelta(days=1)


@pytest.fixture(scope='module', autouse=True)
def revocation_records_removed(app):
    with app.app_context():
        last = db.session.query(db.func.max(RevokedSerial.id)).scalar() or 0
    yield
    with app.app_context():
        RevokedSerial.query.filter(RevokedSerial.id > last).delete()
        db.session.commit()


@contextlib.contextmanager
def option_policy(app, ca_id, operations=('issuance',), option=True, **columns):
    """A policy holding the issuance of *ca_id* for approval, its ACME renewals let through."""
    with approval_policy(app, ca_id, f'arw-{uuid.uuid4().hex[:8]}', operations) as pid:
        set_policy(app, pid, **{OPTION: option}, **columns)
        yield pid


def set_policy(app, pid, **columns):
    with app.app_context():
        policy = db.session.get(CertificatePolicy, pid)
        for column, value in columns.items():
            setattr(policy, column, value)
        db.session.commit()


def new_account(app):
    account = _new_account(app)
    _ACCOUNTS.append(account['account_id'])
    return account


def request_of(names, key=None, extensions=(), **subject):
    """A CSR for *names*, its subject the first one (or COMMON_NAME) plus the attributes given."""
    subject = {'COMMON_NAME': names[0], **subject}
    attributes = [x509.NameAttribute(getattr(NameOID, k), v) for k, v in subject.items() if v]
    builder = (x509.CertificateSigningRequestBuilder().subject_name(x509.Name(attributes))
               .add_extension(x509.SubjectAlternativeName([x509.DNSName(n) for n in names]), critical=False))
    for extension in extensions:
        builder = builder.add_extension(extension, critical=False)
    return builder.sign(key or ec.generate_private_key(ec.SECP256R1()), hashes.SHA256())


def dns(*names):
    return [{'type': 'dns', 'value': n} for n in names]


def ready(app, account, names, **order_columns):
    return _ready_order(app, account, dns(*names), **order_columns)


def finalize(client, account, order_id, csr):
    return _signed(client, account, f'/acme/order/{order_id}/finalize',
                   {'csr': _b64u(csr.public_bytes(serialization.Encoding.DER))})


def order_status(client, account, names, app, csr=None, **order_columns):
    """The status a new order for *names* gets from its finalize, and its id."""
    order_id = ready(app, account, names, **order_columns)
    r = finalize(client, account, order_id, csr or request_of([n.lower().rstrip('.') for n in names]))
    assert r.status_code == 200, r.get_json()
    return r.get_json()['status'], order_id


def age(app, order_id, elapsed=80 * DAY, lifetime=90 * DAY):
    """The certificate of an order as one issued *elapsed* ago for *lifetime*: same names, key and
    serial, other dates. Returns its bounds."""
    with app.app_context():
        row = AcmeOrder.query.filter_by(order_id=order_id).one().certificate
        old = x509.load_pem_x509_certificate(base64.b64decode(row.crt))
        start = utc_now().replace(microsecond=0) - elapsed
        builder = (x509.CertificateBuilder().subject_name(old.subject).issuer_name(old.issuer)
                   .public_key(old.public_key()).serial_number(old.serial_number)
                   .not_valid_before(start).not_valid_after(start + lifetime))
        for extension in old.extensions:
            builder = builder.add_extension(extension.value, extension.critical)
        aged = builder.sign(ec.generate_private_key(ec.SECP256R1()), hashes.SHA256())
        row.crt = base64.b64encode(aged.public_bytes(serialization.Encoding.PEM)).decode()
        row.valid_from, row.valid_to = start, start + lifetime
        db.session.commit()
        return start, start + lifetime


@contextlib.contextmanager
def in_order(app, order_id):
    with app.app_context():
        order = AcmeOrder.query.filter_by(order_id=order_id).one()
        yield order
        db.session.commit()


@pytest.fixture
def prior(app, client, acme_ca):
    """An account whose certificate for the domain, got from a valid order, is 10 days from its end."""
    account = new_account(app)
    status, order_id = order_status(client, account, [acme_ca[1]], app)
    assert status == 'valid'
    age(app, order_id)
    return account, order_id


@pytest.fixture
def profiles(app):
    """Sets the ACME profiles for the test."""
    def put(config):
        with app.app_context():
            SystemConfig.query.filter_by(key='acme_profiles').delete()
            if config is not None:
                db.session.add(SystemConfig(key='acme_profiles', value=json.dumps(config)))
            db.session.commit()
    yield put
    put(None)


def test_a_renewal_near_the_end_is_issued_at_once_and_audited(app, client, acme_ca, prior):
    account, prior_id = prior
    with option_policy(app, acme_ca[0]) as pid:
        status, order_id = order_status(client, account, [acme_ca[1]], app)
        assert status == 'valid'
        assert requests_of(app, pid) == []
        with app.app_context():
            name = db.session.get(CertificatePolicy, pid).name
            renewed = AcmeOrder.query.filter_by(order_id=prior_id).one()
            assert renewed.renewal_exempted_order == order_id
            entry, = AuditLog.query.filter_by(action='acme.order.approval_waived', resource_id=order_id).all()
            assert entry.resource_type == 'acme_order' and entry.success
            assert f'"{name}"' in entry.details
            assert f'#{renewed.certificate_id},' in entry.details
            assert renewed.certificate.serial_number in entry.details
            issued = AcmeOrder.query.filter_by(order_id=order_id).one().certificate_id
            assert entry.details.endswith(f'; issued certificate #{issued}')


def waivers(app, order_id):
    with app.app_context():
        return [e.details for e in AuditLog.query.filter_by(action='acme.order.approval_waived',
                                                            resource_id=order_id)]


def test_without_the_option_a_renewal_is_held(app, client, acme_ca, prior):
    with option_policy(app, acme_ca[0], option=False) as pid:
        assert order_status(client, prior[0], [acme_ca[1]], app)[0] == 'processing'
        assert len(requests_of(app, pid)) == 1


def test_a_first_certificate_is_held(app, client, acme_ca):
    with option_policy(app, acme_ca[0]) as pid:
        _status, order_id = order_status(client, new_account(app), [acme_ca[1]], app)
        assert _status == 'processing'
        (_id, status, data, _cert), = requests_of(app, pid)
        assert status == 'pending' and data['order_id'] == order_id
        with app.app_context():
            assert AuditLog.query.filter_by(action='acme.order.approval_waived',
                                            resource_id=order_id).count() == 0


# --- the certificate renewed (account, names, CA, profile) ---

def test_the_certificate_of_another_account_is_not_renewed(app, client, acme_ca, prior):
    with option_policy(app, acme_ca[0]):
        assert order_status(client, new_account(app), [acme_ca[1]], app)[0] == 'processing'


def test_a_deactivated_account_renews_nothing(app, acme_ca, prior):
    account, prior_id = prior
    order_id = ready(app, account, [acme_ca[1]])
    with option_policy(app, acme_ca[0]) as pid, app.app_context():
        AcmeAccount.query.filter_by(account_id=account['account_id']).one().status = 'deactivated'
        db.session.commit()
        service = AcmeService(base_url=BASE)
        pem = request_of([acme_ca[1]]).public_bytes(serialization.Encoding.PEM).decode()
        assert service.finalize_order(order_id, pem) == (True, None)
        assert service._pending_approval.policy_id == pid


def test_an_order_not_valid_renews_nothing(app, client, acme_ca, prior):
    with in_order(app, prior[1]) as order:
        order.status = 'invalid'
    with option_policy(app, acme_ca[0]):
        assert order_status(client, prior[0], [acme_ca[1]], app)[0] == 'processing'


@pytest.mark.parametrize('before,after,expected', [
    (['a.{d}', 'b.{d}'], ['a.{d}'], 'processing'),
    (['a.{d}'], ['a.{d}', 'b.{d}'], 'processing'),
    (['a.{d}'], ['*.a.{d}'], 'processing'),
    (['a.{d}', 'b.{d}'], ['B.{d}.', 'a.{d}'], 'valid'),
])
def test_the_names_are_the_same_set(app, client, acme_ca, before, after, expected):
    account = new_account(app)
    before, after = ([n.format(d=acme_ca[1]) for n in names] for names in (before, after))
    status, order_id = order_status(client, account, before, app, csr=request_of(before, COMMON_NAME=None))
    assert status == 'valid'
    age(app, order_id)
    csr = request_of([n.lower().rstrip('.') for n in after], COMMON_NAME=None)
    with option_policy(app, acme_ca[0]):
        assert order_status(client, account, after, app, csr=csr)[0] == expected


def test_identifiers_compare_by_type_and_normalized_value():
    names = renewal_exemption._names
    ip6 = {'type': 'ip', 'value': '2001:DB8:0::1'}
    assert names(json.dumps([ip6] + dns('A.example.'))) == names(json.dumps(
        dns('a.example') + [{'type': 'ip', 'value': '2001:db8::1'}]))
    assert names(json.dumps(dns('192.0.2.1'))) != names(json.dumps([{'type': 'ip', 'value': '192.0.2.1'}]))


def test_another_issuing_ca_holds_the_order(app, client, create_ca, acme_ca, prior):
    other = create_ca(cn=f'ACME renewal CA {uuid.uuid4().hex[:6]}')['id']
    with app.app_context():
        AcmeLocalDomain.query.filter_by(domain=acme_ca[1]).one().issuing_ca_id = other
        db.session.commit()
    with option_policy(app, other):
        assert order_status(client, prior[0], [acme_ca[1]], app)[0] == 'processing'
    with app.app_context():
        AcmeLocalDomain.query.filter_by(domain=acme_ca[1]).one().issuing_ca_id = acme_ca[0]
        db.session.commit()


def test_another_profile_holds_the_order(app, client, acme_ca, profiles):
    profiles({'one': {'validity_days': 90}, 'two': {'validity_days': 90}})
    account = new_account(app)
    _status, order_id = order_status(client, account, [acme_ca[1]], app, profile='one')
    age(app, order_id)
    with option_policy(app, acme_ca[0]):
        assert order_status(client, account, [acme_ca[1]], app, profile='two')[0] == 'processing'
        assert order_status(client, account, [acme_ca[1]], app)[0] == 'processing'
        assert order_status(client, account, [acme_ca[1]], app, profile='one')[0] == 'valid'


@pytest.fixture
def template(app):
    with app.app_context():
        row = CertificateTemplate(name=f'arw-{uuid.uuid4().hex[:8]}', template_type='web_server',
                                  extensions_template=json.dumps({'extended_key_usage': ['serverAuth']}))
        db.session.add(row)
        db.session.commit()
        template_id = row.id
    yield template_id
    with app.app_context():
        Certificate.query.filter_by(template_id=template_id).update({'template_id': None})
        CertificateTemplate.query.filter_by(id=template_id).delete()
        db.session.commit()


def test_a_profile_bound_to_another_template_since_holds_the_order(app, client, acme_ca, profiles, template):
    profiles({'one': {'validity_days': 90}})
    account = new_account(app)
    _status, order_id = order_status(client, account, [acme_ca[1]], app, profile='one')
    age(app, order_id)
    profiles({'one': {'validity_days': 90, 'template_id': template}})
    with option_policy(app, acme_ca[0]):
        assert order_status(client, account, [acme_ca[1]], app, profile='one')[0] == 'processing'


def test_a_profile_with_a_template_renews(app, client, acme_ca, profiles, template):
    profiles({'one': {'validity_days': 90, 'template_id': template}})
    account = new_account(app)
    _status, order_id = order_status(client, account, [acme_ca[1]], app, profile='one')
    age(app, order_id)
    with option_policy(app, acme_ca[0]):
        assert order_status(client, account, [acme_ca[1]], app, profile='one')[0] == 'valid'


# --- its state: revoked, suspended, dates ---

@pytest.mark.parametrize('reason,row_forgets', [
    ('superseded', False), ('certificateHold', False), ('superseded', True)])
def test_a_revoked_or_suspended_certificate_is_not_renewed(app, client, acme_ca, prior, reason, row_forgets):
    from services.cert_service import CertificateService
    account, prior_id = prior
    with app.app_context():
        cert_id = AcmeOrder.query.filter_by(order_id=prior_id).one().certificate_id
        CertificateService.revoke_certificate(cert_id=cert_id, reason=reason, username='test')
        if row_forgets:  # the CA's record alone says it
            row = db.session.get(Certificate, cert_id)
            row.revoked, row.revoked_at, row.revoke_reason = False, None, None
            db.session.commit()
    with option_policy(app, acme_ca[0]):
        assert order_status(client, account, [acme_ca[1]], app)[0] == 'processing'


def test_an_expired_certificate_is_not_renewed(app, client, acme_ca, prior):
    age(app, prior[1], elapsed=91 * DAY)
    with option_policy(app, acme_ca[0]):
        assert order_status(client, prior[0], [acme_ca[1]], app)[0] == 'processing'


def test_a_certificate_far_from_its_end_is_not_renewed(app, client, acme_ca, prior):
    age(app, prior[1], elapsed=50 * DAY)
    with option_policy(app, acme_ca[0]):
        assert order_status(client, prior[0], [acme_ca[1]], app)[0] == 'processing'


@pytest.fixture
def renew_before(app):
    def put(days):
        with app.app_context():
            SystemConfig.query.filter_by(key='auto_renewal_days').delete()
            if days is not None:
                db.session.add(SystemConfig(key='auto_renewal_days', value=str(days)))
            db.session.commit()
    with app.app_context():
        row = SystemConfig.query.filter_by(key='auto_renewal_days').first()
        found = row.value if row else None
    put(None)
    yield put
    put(found)


# (lifetime, auto_renewal_days, how long before notAfter the exemption opens)
WINDOWS = [
    (90 * DAY, None, 31.8 * DAY),          # ARI: 30 days, and 2 % of the lifetime before
    (timedelta(hours=1), None, timedelta(minutes=30)),  # ARI: a third, and a sixth before
    (300 * DAY, None, 100 * DAY),          # the last third comes before the ARI window (36 days)
    (300 * DAY, 100, 106 * DAY),           # the lead time an administrator set moves ARI first
]


@pytest.mark.parametrize('lifetime,days,opens', WINDOWS)
@pytest.mark.parametrize('offset,expected', [(timedelta(0), 'valid'), (-timedelta(seconds=1), 'processing')])
def test_the_exemption_opens_with_the_earlier_of_ari_and_last_third(
        app, client, acme_ca, prior, renew_before, monkeypatch, lifetime, days, opens, offset, expected):
    renew_before(days)
    not_before, not_after = age(app, prior[1], elapsed=lifetime / 2, lifetime=lifetime)
    with app.app_context():
        row = AcmeOrder.query.filter_by(order_id=prior[1]).one().certificate
        announced = ari.build_renewal_info(row, days)['suggestedWindow']['start']
    third = not_after - lifetime / 3
    assert not_after - opens == min(third, ari.datetime.fromisoformat(announced.rstrip('Z')))
    monkeypatch.setattr(renewal_exemption, 'utc_now', lambda: not_after - opens + offset)
    with option_policy(app, acme_ca[0]):
        assert order_status(client, prior[0], [acme_ca[1]], app)[0] == expected


def test_the_exemption_closes_at_not_after(app, client, acme_ca, prior, monkeypatch):
    _start, not_after = age(app, prior[1])
    monkeypatch.setattr(renewal_exemption, 'utc_now', lambda: not_after)
    with option_policy(app, acme_ca[0]):
        assert order_status(client, prior[0], [acme_ca[1]], app)[0] == 'processing'


# --- the newest certificate is the one judged ---

@pytest.fixture
def renewed(app, client, acme_ca, prior):
    """The prior certificate replaced, before any policy, by a fresh one."""
    status, order_id = order_status(client, prior[0], [acme_ca[1]], app)
    assert status == 'valid'
    return prior[0], prior[1], order_id


def test_a_certificate_already_renewed_exempts_nothing(app, client, acme_ca, renewed):
    with option_policy(app, acme_ca[0]):
        assert order_status(client, renewed[0], [acme_ca[1]], app)[0] == 'processing'


def test_the_newest_certificate_in_its_window_is_renewed(app, client, acme_ca, renewed):
    account, prior_id, newest_id = renewed
    age(app, newest_id)
    with option_policy(app, acme_ca[0]):
        _status, order_id = order_status(client, account, [acme_ca[1]], app)
        assert _status == 'valid'
        with app.app_context():
            assert AcmeOrder.query.filter_by(order_id=newest_id).one().renewal_exempted_order == order_id
            assert AcmeOrder.query.filter_by(order_id=prior_id).one().renewal_exempted_order is None


def test_a_revoked_newer_certificate_closes_the_exemption(app, client, acme_ca, renewed):
    from services.cert_service import CertificateService
    account, _prior_id, newest_id = renewed
    age(app, newest_id)
    with app.app_context():
        CertificateService.revoke_certificate(
            cert_id=AcmeOrder.query.filter_by(order_id=newest_id).one().certificate_id,
            reason='keyCompromise', username='test')
    with option_policy(app, acme_ca[0]):
        assert order_status(client, account, [acme_ca[1]], app)[0] == 'processing'


def test_a_deleted_newer_certificate_closes_the_exemption(app, client, acme_ca, renewed):
    with in_order(app, renewed[2]) as order:  # what a deletion leaves
        order.certificate_id = None
    with option_policy(app, acme_ca[0]):
        assert order_status(client, renewed[0], [acme_ca[1]], app)[0] == 'processing'


def test_a_deleted_older_certificate_changes_nothing(app, client, acme_ca, renewed):
    account, prior_id, newest_id = renewed
    age(app, newest_id)
    with in_order(app, prior_id) as order:
        order.certificate_id = None
        # Its last possible issuance, an approval at the very end, precedes the newest certificate
        order.expires = utc_now() - timedelta(days=7, minutes=5)
    with option_policy(app, acme_ca[0]):
        assert order_status(client, account, [acme_ca[1]], app)[0] == 'valid'


def test_an_older_order_that_issued_last_closes_the_exemption(app, client, acme_ca, prior):
    """Two orders opened, the first one finalized last: its certificate, deleted since, was the newest."""
    account, _prior_id = prior
    name = acme_ca[1]
    first, second = ready(app, account, [name]), ready(app, account, [name])
    for order_id in (second, first):
        assert finalize(client, account, order_id, request_of([name])).get_json()['status'] == 'valid'
    age(app, second)
    with in_order(app, first) as order:
        order.certificate_id = None
    with option_policy(app, acme_ca[0]):
        assert order_status(client, account, [name], app)[0] == 'processing'


@pytest.mark.parametrize('certificate_deleted', [False, True])
def test_deleting_the_newest_order_closes_the_exemption_of_the_others(
        app, client, auth_client, acme_ca, renewed, certificate_deleted):
    account, prior_id, newest_id = renewed
    other_names = [f'other.{acme_ca[1]}']
    _status, other_id = order_status(client, account, other_names, app)
    age(app, other_id)
    with in_order(app, newest_id) as order:
        newest_pk = order.id
        if certificate_deleted:
            order.certificate_id = None
    assert auth_client.delete(f'/api/v2/acme/orders/{newest_pk}').status_code == 200
    with option_policy(app, acme_ca[0]):
        assert order_status(client, account, [acme_ca[1]], app)[0] == 'processing'
        assert order_status(client, account, other_names, app)[0] == 'valid'


def test_an_order_of_unreadable_names_is_still_deletable(app, client, auth_client, acme_ca, renewed):
    _account, prior_id, newest_id = renewed
    for order_id in (prior_id, newest_id):
        with in_order(app, order_id) as order:
            order.identifiers, pk = 'not json', order.id
        assert auth_client.delete(f'/api/v2/acme/orders/{pk}').status_code == 200


def test_deleting_an_order_that_issued_nothing_closes_nothing(app, client, auth_client, acme_ca, prior):
    with in_order(app, ready(app, prior[0], [acme_ca[1]])) as order:
        order.status = 'invalid'
        pk = order.id
    assert auth_client.delete(f'/api/v2/acme/orders/{pk}').status_code == 200
    with option_policy(app, acme_ca[0]):
        assert order_status(client, prior[0], [acme_ca[1]], app)[0] == 'valid'


def test_one_exemption_leads_to_no_second_one(app, client, acme_ca, prior):
    with option_policy(app, acme_ca[0]):
        assert order_status(client, prior[0], [acme_ca[1]], app)[0] == 'valid'
        assert order_status(client, prior[0], [acme_ca[1]], app)[0] == 'processing'


def test_replaces_grants_nothing_more(app, client, acme_ca, renewed):
    """Naming the older certificate, still in its window, does not make it the one judged."""
    account, prior_id, _newest = renewed
    with app.app_context():
        row = AcmeOrder.query.filter_by(order_id=prior_id).one().certificate
        cert = x509.load_pem_x509_certificate(base64.b64decode(row.crt))
    aki = cert.extensions.get_extension_for_class(x509.AuthorityKeyIdentifier).value.key_identifier
    serial = cert.serial_number.to_bytes(cert.serial_number.bit_length() // 8 + 1, 'big')
    certid = f'{_b64u(aki)}.{_b64u(serial)}'
    with app.app_context():
        assert ari.certid_is_owned_by_account(certid, account['account_id'])
    with option_policy(app, acme_ca[0]):
        assert order_status(client, account, [acme_ca[1]], app, replaces=certid)[0] == 'processing'


# --- the request ---

def chosen_dates():
    """Dates a client may ask for that put its certificate in its last third at once."""
    now = utc_now().replace(microsecond=0)
    return {'not_before': now - timedelta(minutes=14), 'not_after': now + timedelta(minutes=6)}


def test_a_certificate_of_requested_dates_exempts_nothing(app, client, acme_ca):
    """Else each short certificate would open the renewal the next one is issued by."""
    account = new_account(app)
    status, order_id = order_status(client, account, [acme_ca[1]], app, **chosen_dates())
    assert status == 'valid'
    with app.app_context():
        row = AcmeOrder.query.filter_by(order_id=order_id).one().certificate
        assert row.valid_to - row.valid_from == timedelta(minutes=20)
    with option_policy(app, acme_ca[0]):
        assert order_status(client, account, [acme_ca[1]], app)[0] == 'processing'


@pytest.mark.parametrize('column', ['not_before', 'not_after'])
def test_dates_asked_by_the_earlier_order_hold_the_renewal(app, client, acme_ca, prior, column):
    with in_order(app, prior[1]) as order:
        setattr(order, column, utc_now())
    with option_policy(app, acme_ca[0]):
        assert order_status(client, prior[0], [acme_ca[1]], app)[0] == 'processing'


@pytest.mark.parametrize('columns', [('not_before',), ('not_after',), ('not_before', 'not_after')])
def test_an_order_asking_for_dates_is_held(app, client, acme_ca, prior, columns):
    dates = {c: v for c, v in chosen_dates().items() if c in columns}
    with option_policy(app, acme_ca[0]):
        assert order_status(client, prior[0], [acme_ca[1]], app, **dates)[0] == 'processing'


@pytest.mark.parametrize('before,after,expected', [
    ({}, {'ORGANIZATION_NAME': 'Example Bank'}, 'processing'),
    ({'ORGANIZATION_NAME': 'Example'}, {'ORGANIZATION_NAME': 'Example Bank'}, 'processing'),
    ({'ORGANIZATION_NAME': 'Example'}, {}, 'processing'),
    ({'ORGANIZATION_NAME': 'Example'}, {'ORGANIZATION_NAME': 'Example'}, 'valid'),
])
def test_the_subject_is_the_one_requested_before(app, client, acme_ca, before, after, expected):
    account, name = new_account(app), acme_ca[1]
    _status, order_id = order_status(client, account, [name], app, csr=request_of([name], **before))
    age(app, order_id)
    with option_policy(app, acme_ca[0]):
        assert order_status(client, account, [name], app, csr=request_of([name], **after))[0] == expected


@pytest.mark.parametrize('before,after,expected', [
    ('CN=a,O=Example', 'O=Example', 'valid'),
    ('CN=a', '', 'valid'),
    ('', 'CN=b', 'valid'),
    ('CN=a,O=Example', 'CN=b,O=Example', 'valid'),
    ('CN=a+O=Example', 'O=Example', 'valid'),
    ('O=Example,OU=One', 'OU=One,O=Example', 'processing'),
    ('CN=a,O=Example', 'CN=a,O=Example,C=FR', 'processing'),
    ('CN=a,O=Example', 'CN=a', 'processing'),
])
def test_common_names_are_not_compared(app, client, acme_ca, before, after, expected):
    """A client that drops its CN, or orders its names otherwise, still renews; the rest is ordered."""
    account, names = new_account(app), [f'a.{acme_ca[1]}', f'b.{acme_ca[1]}']

    def csr(subject):
        text = subject.replace('CN=a', f'CN={names[0]}').replace('CN=b', f'CN={names[1]}')
        builder = x509.CertificateSigningRequestBuilder().subject_name(x509.Name.from_rfc4514_string(text))
        return (builder.add_extension(x509.SubjectAlternativeName([x509.DNSName(n) for n in names]), critical=False)
                .sign(ec.generate_private_key(ec.SECP256R1()), hashes.SHA256()))
    status, order_id = order_status(client, account, names, app, csr=csr(before))
    assert status == 'valid'
    age(app, order_id)
    with option_policy(app, acme_ca[0]):
        assert order_status(client, account, list(reversed(names)), app, csr=csr(after))[0] == expected


def key_usage(*bits):
    return x509.KeyUsage(**{**no_key_usage_bits(), **dict.fromkeys(bits, True)})


SERVER = x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH])
SERVER_CLIENT = x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH, ExtendedKeyUsageOID.CLIENT_AUTH])
TLS_PAIR = key_usage('digital_signature', 'key_encipherment')
STAPLE = x509.TLSFeature([x509.TLSFeatureType.status_request])


def usage_case(name, before, after, expected):
    return pytest.param(before, after, expected, id=name)


@pytest.mark.parametrize('before,after,expected', [
    usage_case('none-none', [], [], 'valid'),
    usage_case('none-server', [], [SERVER], 'valid'),
    usage_case('none-defaults', [], [TLS_PAIR, SERVER], 'valid'),
    usage_case('client-dropped', [SERVER_CLIENT], [SERVER], 'valid'),
    usage_case('client-to-none', [SERVER_CLIENT], [], 'valid'),
    usage_case('staple-kept', [STAPLE], [STAPLE], 'valid'),
    usage_case('refused-eku', [], [x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CODE_SIGNING])], 'valid'),
    usage_case('client-added', [], [SERVER_CLIENT], 'processing'),
    usage_case('agreement-added', [], [key_usage('key_agreement')], 'processing'),
    usage_case('staple-added', [], [STAPLE], 'processing'),
    usage_case('staple-dropped', [STAPLE], [], 'processing'),
    usage_case('nocheck-added', [], [x509.OCSPNoCheck()], 'processing'),
    usage_case('ku-widened', [key_usage('digital_signature')], [TLS_PAIR], 'processing'),
    usage_case('ku-dropped-to-default', [key_usage('digital_signature')], [], 'processing'),
])
def test_a_renewal_asks_for_no_more_than_the_request_before(app, client, acme_ca, before, after, expected):
    account, name = new_account(app), acme_ca[1]
    _status, order_id = order_status(client, account, [name], app, csr=request_of([name], extensions=before))
    age(app, order_id)
    with option_policy(app, acme_ca[0]):
        assert order_status(client, account, [name], app,
                            csr=request_of([name], extensions=after))[0] == expected


def test_a_template_that_sets_the_purposes_leaves_the_others_compared(app, client, acme_ca, profiles, template):
    """The template sets the extended key usages: those of the CSRs reach no certificate, its key usage does."""
    profiles({'one': {'validity_days': 90, 'template_id': template}})
    account, name = new_account(app), acme_ca[1]
    _status, order_id = order_status(client, account, [name], app, profile='one')
    age(app, order_id)
    with option_policy(app, acme_ca[0]):
        wider = request_of([name], extensions=[key_usage('key_agreement')])
        assert order_status(client, account, [name], app, profile='one', csr=wider)[0] == 'processing'
        purposes = request_of([name], extensions=[SERVER_CLIENT])
        assert order_status(client, account, [name], app, profile='one', csr=purposes)[0] == 'valid'


def test_the_compared_usages_are_those_the_signature_gives():
    """RSA keeps the bits as asked: the certificate then shows what the comparison read."""
    from services.trust_store.csr_operations_mixin import CSROperationsMixin, server_leaf_usages
    ca_key, key = (rsa.generate_private_key(65537, 2048) for _ in range(2))
    name, now = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'Usage CA')]), utc_now()
    ca_cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(ca_key.public_key())
               .serial_number(1).not_valid_before(now - DAY).not_valid_after(now + 900 * DAY)
               .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
               .sign(ca_key, hashes.SHA256()))
    for extensions in ([], [TLS_PAIR, SERVER], [key_usage('digital_signature', 'data_encipherment'), SERVER_CLIENT],
                       [x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CODE_SIGNING])], [STAPLE], [x509.OCSPNoCheck()]):
        csr = request_of(['a.example'], key=key, extensions=extensions)
        cert = x509.load_pem_x509_certificate(CSROperationsMixin.sign_csr(
            csr.public_bytes(serialization.Encoding.PEM), ca_cert, ca_key))
        found = {e.oid: e.value for e in cert.extensions}
        usages = server_leaf_usages(csr)
        bits = found[x509.KeyUsage.oid]
        assert usages.key_usage == {b for b in ('digital_signature', 'content_commitment', 'key_encipherment',
                                                'data_encipherment', 'key_agreement') if getattr(bits, b)}
        assert usages.ekus == set(found[x509.ExtendedKeyUsage.oid])
        assert usages.tls_features == (frozenset(found[x509.TLSFeature.oid]) if STAPLE in extensions else None)
        assert usages.ocsp_no_check == (x509.OCSPNoCheck.oid in found)


def test_a_row_holding_another_certificate_is_not_renewed(app, client, acme_ca, prior):
    """The key of the certificate is the one its order asked for, else it is not what the order got."""
    with in_order(app, prior[1]) as order:
        order.csr = request_of([acme_ca[1]]).public_bytes(serialization.Encoding.PEM).decode()
    with option_policy(app, acme_ca[0]):
        assert order_status(client, prior[0], [acme_ca[1]], app)[0] == 'processing'


# --- the policies ---

def test_a_policy_governing_renewals_too_holds_it_whatever_its_option(app, client, acme_ca, prior):
    with option_policy(app, acme_ca[0], operations=('issuance', 'renewal')) as pid:
        assert order_status(client, prior[0], [acme_ca[1]], app)[0] == 'processing'
        assert len(requests_of(app, pid)) == 1


@pytest.mark.parametrize('option', [True, False])
def test_a_policy_governing_renewals_alone_still_holds_no_acme_order(app, client, acme_ca, prior, option):
    with option_policy(app, acme_ca[0], operations=('renewal',), option=option) as renewals, \
            option_policy(app, acme_ca[0]):
        assert order_status(client, prior[0], [acme_ca[1]], app)[0] == 'valid'
        assert requests_of(app, renewals) == []


@pytest.mark.parametrize('second', [
    {'option': False}, {'option': True, 'operations': ('issuance', 'renewal')}])
def test_every_policy_must_let_it_through(app, client, acme_ca, prior, second):
    """The one that still holds the renewal decides it, though the option comes first by priority."""
    account, prior_id = prior
    with option_policy(app, acme_ca[0], priority=1) as first, \
            option_policy(app, acme_ca[0], priority=5, **second) as holding:
        assert order_status(client, account, [acme_ca[1]], app)[0] == 'processing'
        assert requests_of(app, first) == []
        assert len(requests_of(app, holding)) == 1
    with app.app_context():  # the certificate still has its exemption
        assert AcmeOrder.query.filter_by(order_id=prior_id).one().renewal_exempted_order is None


def test_a_certificate_that_exempted_an_order_leaves_the_next_to_the_first_policy(app, client, acme_ca, prior):
    account, prior_id = prior
    with in_order(app, prior_id) as order:
        order.renewal_exempted_order = 'an order being issued'
    with option_policy(app, acme_ca[0], priority=1) as first, \
            option_policy(app, acme_ca[0], priority=5, option=False) as second:
        assert order_status(client, account, [acme_ca[1]], app)[0] == 'processing'
        assert len(requests_of(app, first)) == 1 and requests_of(app, second) == []


def test_the_rules_bind_an_exempted_renewal_which_keeps_its_exemption(app, client, acme_ca, prior):
    account, prior_id = prior
    with option_policy(app, acme_ca[0], rules=json.dumps({'allowed_key_types': ['EC-P384']})) as pid:
        order_id = ready(app, account, [acme_ca[1]])
        refused = finalize(client, account, order_id, request_of([acme_ca[1]]))
        assert refused.status_code == 400
        assert refused.get_json()['type'] == 'urn:ietf:params:acme:error:badCSR'
        assert waivers(app, order_id) == []
        # Nothing was issued: the amended request is exempted
        r = finalize(client, account, order_id,
                     request_of([acme_ca[1]], key=ec.generate_private_key(ec.SECP384R1())))
        assert r.get_json()['status'] == 'valid', r.get_json()
        assert requests_of(app, pid) == [] and len(waivers(app, order_id)) == 1


@pytest.fixture
def bound_account(app, prior):
    """The account of the prior certificate, registered with an external account binding."""
    kid = f'eab-arw-{uuid.uuid4().hex}'
    with app.app_context():
        db.session.add(AcmeEabCredential(kid=kid, hmac_key_b64='c2VjcmV0', status='used',
                                         used_by_account_id=prior[0]['account_id']))
        db.session.commit()
    yield prior[0]
    with app.app_context():
        AcmeEabIssuance.query.filter_by(eab_kid=kid).delete()
        AcmeEabCredential.query.filter_by(kid=kid).delete()
        db.session.commit()


def test_a_quota_reached_after_the_claim_gives_the_exemption_back(
        app, client, acme_ca, bound_account, monkeypatch):
    from services.acme import eab_limits
    with option_policy(app, acme_ca[0]):
        order_id = ready(app, bound_account, [acme_ca[1]])
        with monkeypatch.context() as m:
            m.setattr(eab_limits, 'reserve', lambda *a, **k: (None, eab_limits.QuotaRefusal('reached', 60)))
            assert finalize(client, bound_account, order_id, request_of([acme_ca[1]])).status_code == 429
        r = finalize(client, bound_account, order_id, request_of([acme_ca[1]]))
        assert r.get_json()['status'] == 'valid', r.get_json()


def test_a_quota_that_cannot_be_read_gives_the_exemption_back(
        app, client, acme_ca, bound_account, monkeypatch):
    from services.acme import eab_limits

    def broken(*_a, **_k):
        raise RuntimeError('quota unreadable')
    with option_policy(app, acme_ca[0]):
        with monkeypatch.context() as m:
            m.setattr(eab_limits, 'reserve', broken)
            order_id = ready(app, bound_account, [acme_ca[1]])
            assert finalize(client, bound_account, order_id, request_of([acme_ca[1]])).status_code == 500
        assert order_status(client, bound_account, [acme_ca[1]], app)[0] == 'valid'


def test_a_signature_that_breaks_gives_the_exemption_back(app, client, acme_ca, prior, monkeypatch):
    from services.acme.mixins.issuance import IssuanceMixin

    def broken(*_a, **_k):
        raise RuntimeError('signer gone')
    account, prior_id = prior
    with option_policy(app, acme_ca[0]):
        with monkeypatch.context() as m:
            m.setattr(IssuanceMixin, '_sign_certificate_with_ca', broken)
            order_id = ready(app, account, [acme_ca[1]])
            assert finalize(client, account, order_id, request_of([acme_ca[1]])).status_code == 500
            assert waivers(app, order_id) == []
        assert order_status(client, account, [acme_ca[1]], app)[0] == 'valid'


def test_a_certificate_stored_before_the_failure_keeps_its_claim(app, client, acme_ca, prior, monkeypatch):
    from services import webhook_service

    def broken(*_a, **_k):
        raise RuntimeError('after the commit')
    account, prior_id = prior
    with option_policy(app, acme_ca[0]):
        with monkeypatch.context() as m:
            m.setattr(webhook_service, 'emit_cert_issued', broken)
            order_id = ready(app, account, [acme_ca[1]])
            assert finalize(client, account, order_id, request_of([acme_ca[1]])).status_code == 500
        with app.app_context():
            assert AcmeOrder.query.filter_by(order_id=prior_id).one().renewal_exempted_order == order_id
            stored = db.session.query(db.func.max(Certificate.id)).scalar()
        waived, = waivers(app, order_id)  # a certificate exists without approval: the audit says so
        assert waived.endswith(f'; issued certificate #{stored}')
        assert order_status(client, account, [acme_ca[1]], app)[0] == 'processing'


# --- doubt, concurrency, requests already waiting ---

def test_a_failed_search_holds_the_order(app, client, acme_ca, prior, monkeypatch):
    def broken(*_a, **_k):
        raise RuntimeError('orders unreadable')
    monkeypatch.setattr(renewal_exemption, 'renewed_order', broken)
    with option_policy(app, acme_ca[0]) as pid:
        assert order_status(client, prior[0], [acme_ca[1]], app)[0] == 'processing'
        assert len(requests_of(app, pid)) == 1


@pytest.mark.parametrize('column,value', [('identifiers', 'not json'), ('csr', None)])
def test_an_unreadable_earlier_order_holds_the_order(app, client, acme_ca, prior, column, value):
    with in_order(app, prior[1]) as order:
        setattr(order, column, value)
    with option_policy(app, acme_ca[0]):
        assert order_status(client, prior[0], [acme_ca[1]], app)[0] == 'processing'


def test_two_finalizes_at_once_get_one_exemption(app, client, acme_ca, prior, monkeypatch):
    """Both find the same certificate to renew before either claims it: one passes, one is held."""
    account, _prior_id = prior
    first, second = ready(app, account, [acme_ca[1]]), ready(app, account, [acme_ca[1]])
    found, answers = renewal_exemption.renewed_order, {}

    def other_finalize_first(order, *args):
        renewed_by = found(order, *args)
        if order.order_id == first and second not in answers:
            answers[second] = None
            answers[second] = finalize(app.test_client(), account, second,
                                       request_of([acme_ca[1]])).get_json()['status']
        return renewed_by
    monkeypatch.setattr(renewal_exemption, 'renewed_order', other_finalize_first)
    with option_policy(app, acme_ca[0]) as pid:
        answers[first] = finalize(client, account, first, request_of([acme_ca[1]])).get_json()['status']
        assert answers == {second: 'valid', first: 'processing'}
        (_id, _status, data, _cert), = requests_of(app, pid)
        assert data['order_id'] == first


def held_reasons(caplog):
    return [r.getMessage() for r in caplog.records
            if r.name == renewal_exemption.__name__ and 'not exempt from approval as a renewal' in r.getMessage()]


def test_the_log_says_a_renewal_came_too_early_and_when_it_is_exempt(app, client, acme_ca, prior, caplog):
    account, prior_id = prior
    start, end = age(app, prior_id, elapsed=timedelta(minutes=7), lifetime=30 * DAY)
    with app.app_context():
        opens = renewal_exemption.window_opens(start, end)
        cert_id = AcmeOrder.query.filter_by(order_id=prior_id).one().certificate_id
    caplog.set_level('INFO', logger=renewal_exemption.__name__)
    with option_policy(app, acme_ca[0]):
        status, order_id = order_status(client, account, [acme_ca[1]], app)
    assert status == 'processing'
    reason, = held_reasons(caplog)
    assert order_id in reason and f'#{cert_id} ' in reason and 'too early' in reason
    assert end.isoformat() in reason and opens.isoformat(timespec='seconds') in reason


def _first(app, client, acme_ca, prior):
    return new_account(app)


def _expired(app, client, acme_ca, prior):
    age(app, prior[1], elapsed=91 * DAY)


def _claimed(app, client, acme_ca, prior):
    with in_order(app, prior[1]) as order:
        order.renewal_exempted_order = 'an order being issued'


def _dated(app, client, acme_ca, prior):
    with in_order(app, prior[1]) as order:
        order.not_after = utc_now() + DAY


def _on_hold(app, client, acme_ca, prior):
    with in_order(app, prior[1]) as order:
        order.certificate.revoked, order.certificate.revoke_reason = True, 'certificateHold'


@pytest.mark.parametrize('change,said', [
    (_first, 'no earlier certificate'), (_expired, 'no longer valid'), (_claimed, 'exempts no other order'),
    (_dated, 'its own dates'), (_on_hold, 'revoked or on hold')])
def test_the_log_says_why_an_order_is_held(app, client, acme_ca, prior, caplog, change, said):
    account = change(app, client, acme_ca, prior) or prior[0]
    caplog.set_level('INFO', logger=renewal_exemption.__name__)
    with option_policy(app, acme_ca[0]):
        assert order_status(client, account, [acme_ca[1]], app)[0] == 'processing'
    reason, = held_reasons(caplog)
    assert said in reason


def test_the_log_names_the_other_policy_that_holds_a_renewal(app, client, acme_ca, prior, caplog):
    caplog.set_level('INFO', logger=renewal_exemption.__name__)
    with option_policy(app, acme_ca[0], priority=1), \
            option_policy(app, acme_ca[0], priority=5, option=False) as holding:
        assert order_status(client, prior[0], [acme_ca[1]], app)[0] == 'processing'
        with app.app_context():
            name = db.session.get(CertificatePolicy, holding).name
    reason, = held_reasons(caplog)
    assert f'"{name}"' in reason


def test_an_exempted_renewal_and_a_policy_without_the_option_log_no_reason(app, client, acme_ca, prior, caplog):
    caplog.set_level('INFO', logger=renewal_exemption.__name__)
    with option_policy(app, acme_ca[0], option=False):
        assert order_status(client, prior[0], [acme_ca[1]], app)[0] == 'processing'
    with option_policy(app, acme_ca[0]):
        assert order_status(client, prior[0], [acme_ca[1]], app)[0] == 'valid'
    assert held_reasons(caplog) == []


def test_turning_the_option_on_frees_no_request_already_waiting(app, client, auth_client, acme_ca, prior):
    account, prior_id = prior
    with option_policy(app, acme_ca[0], option=False) as pid:
        _status, order_id = order_status(client, account, [acme_ca[1]], app)
        (approval_id, *_), = requests_of(app, pid)
        set_policy(app, pid, **{OPTION: True})
        with app.app_context():
            ca = db.session.get(CA, acme_ca[0])
            asked = []
            still = protocol_approval.gate_protocol_issuance(
                'acme', ca=ca, cn=acme_ca[1], san_list=[acme_ca[1]], csr_pem='', identity='x',
                protocol_ref=order_id, still_holding=lambda policies: asked.append(1) or [])
            assert still.id == approval_id and request_data(still)['order_id'] == order_id and asked == []
        assert _signed(client, account, f'/acme/order/{order_id}', None).get_json()['status'] == 'processing'
        approve(auth_client, approval_id)
        assert _signed(client, account, f'/acme/order/{order_id}', None).get_json()['status'] == 'valid'
        with app.app_context():
            assert AcmeOrder.query.filter_by(order_id=prior_id).one().renewal_exempted_order is None
