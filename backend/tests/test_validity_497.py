"""X.509 validity without a ceiling of policy (#497): a duration lasts at least the minimum and
ends strictly before 9999-12-31T23:59:59Z (RFC 5280 §4.1.2.5, reserved for no expiry). Any
input past that is a 400 on every door, compared as integers: never a 500 from date arithmetic."""
import base64
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from cryptography import x509

from models import Certificate, db
from utils.validity import (NO_EXPIRY_NOT_AFTER, ValidityOutOfRange, end_after, seconds_before_no_expiry,
                            validity_days_in_range, validity_seconds_in_range)

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates', 'drop_new_config_rows')

YEAR_DAYS = 365


def _past_end_days():
    return seconds_before_no_expiry() // 86400 + 1


def _leaf(app, cert_id):
    with app.app_context():
        return x509.load_pem_x509_certificate(base64.b64decode(db.session.get(Certificate, cert_id).crt))


class TestTheRule:
    def test_the_bound_is_the_no_expiry_instant(self):
        start = datetime(2026, 1, 1)
        left = seconds_before_no_expiry(start)
        assert start + timedelta(seconds=left) == NO_EXPIRY_NOT_AFTER
        assert validity_seconds_in_range(left - 1, start) and not validity_seconds_in_range(left, start)
        assert validity_days_in_range(1) and validity_days_in_range(100 * YEAR_DAYS)
        assert not validity_days_in_range(0) and not validity_days_in_range(10 ** 7)
        assert not validity_seconds_in_range(2 ** 63 - 1) and not validity_seconds_in_range(59)

    def test_end_after_refuses_instead_of_overflowing(self):
        with pytest.raises(ValidityOutOfRange):
            end_after(datetime(2026, 1, 1), 2 ** 63 - 1)
        with pytest.raises(ValidityOutOfRange):
            end_after(datetime(2026, 1, 1), seconds_before_no_expiry(datetime(2026, 1, 1)))
        assert end_after(datetime(2026, 1, 1), 60) == datetime(2026, 1, 1, 0, 1)


class TestLongDurationsAreIssued:
    def test_twenty_years_under_a_thirty_year_ca(self, app, auth_client, create_ca):
        ca = create_ca(cn=f'497 thirty {uuid.uuid4().hex[:6]}', validityYears=30)
        r = auth_client.post('/api/v2/certificates', json={
            'cn': 'twenty.example.test', 'ca_id': ca['id'], 'san_dns': ['twenty.example.test'],
            'validity_days': 20 * YEAR_DAYS})
        assert r.status_code == 201, r.get_json()
        cert = _leaf(app, r.get_json()['data']['id'])
        left = cert.not_valid_after_utc - datetime.now(timezone.utc)
        assert timedelta(days=20 * YEAR_DAYS - 1) < left <= timedelta(days=20 * YEAR_DAYS)

    @pytest.mark.parametrize('body', [{'validityYears': 100}, {'validityDays': 100 * YEAR_DAYS}])
    def test_a_hundred_year_root(self, app, auth_client, create_ca, body):
        ca = create_ca(cn=f'497 century {uuid.uuid4().hex[:6]}', **body)
        from models import CA
        with app.app_context():
            pem = base64.b64decode(db.session.get(CA, ca['id']).crt)
        cert = x509.load_pem_x509_certificate(pem)
        assert cert.not_valid_after_utc.year >= datetime.now(timezone.utc).year + 99


def _csr_id(auth_client):
    r = auth_client.post('/api/v2/csrs', json={'cn': f'b-{uuid.uuid4().hex[:8]}.example.test'})
    assert r.status_code == 201, r.get_json()
    return r.get_json()['data']['id']


def _issued_id(auth_client, ca):
    cn = f'r-{uuid.uuid4().hex[:8]}.example.test'
    r = auth_client.post('/api/v2/certificates', json={'cn': cn, 'ca_id': ca['id'], 'san_dns': [cn],
                                                       'validity_days': 30})
    assert r.status_code == 201, r.get_json()
    return r.get_json()['data']['id']


def _door(name, auth_client, ca, value, unit):
    """One request per issuance door, naming *value* in *unit* ('days' or 'seconds')."""
    field = f'validity_{unit}'
    if name == 'certificate':
        return auth_client.post('/api/v2/certificates', json={
            'cn': 'huge.example.test', 'ca_id': ca['id'], 'san_dns': ['huge.example.test'], field: value})
    if name == 'csr_sign':
        return auth_client.post(f'/api/v2/csrs/{_csr_id(auth_client)}/sign', json={'ca_id': ca['id'], field: value})
    if name == 'csr_bulk_sign':
        return auth_client.post('/api/v2/csrs/bulk/sign', json={
            'ids': [_csr_id(auth_client)], 'ca_id': ca['id'], field: value})
    if name == 'renew':
        body = {'validity_days': value} if unit == 'days' else {'validity_seconds': value}
        return auth_client.post(f'/api/v2/certificates/{_issued_id(auth_client, ca)}/renew', json=body)
    if name == 'template':
        return auth_client.post('/api/v2/templates', json={
            'name': f'huge-{uuid.uuid4().hex[:8]}', 'template_type': 'server', field: value})
    if name == 'ca':
        body = {'validityDays': value} if unit == 'days' else {'validityYears': value // (365 * 86400) + 1}
        return auth_client.post('/api/v2/cas', json={
            'type': 'root', 'commonName': f'huge {uuid.uuid4().hex[:6]}', 'keyAlgo': 'EC', 'keySize': 256,
            **body})
    if name == 'est':
        return auth_client.patch('/api/v2/est/config', json={field: value})
    if name == 'policy':
        seconds = value * 86400 if unit == 'days' else value
        return auth_client.post('/api/v2/policies', json={
            'name': f'huge-{uuid.uuid4().hex[:8]}', 'policy_type': 'issuance',
            'rules': {'max_validity_seconds': seconds}})
    if name == 'acme_profile':
        spec = {'validity_days': value} if unit == 'days' else {'validity_seconds': value}
        return auth_client.patch('/api/v2/acme/settings', json={'profiles': {'huge': spec}})
    if name == 'https':
        days = value if unit == 'days' else value // 86400 + 1
        return auth_client.post('/api/v2/system/https/regenerate', json={'validity_days': days})
    if name == 'tsa_signer':
        days = value if unit == 'days' else value // 86400 + 1
        return auth_client.post('/api/v2/tsa/signer-certificate', json={'ca_id': ca['id'], 'validity_days': days,
                                                                         'select': False})
    if name == 'cross_sign':
        days = value if unit == 'days' else value // 86400 + 1
        other = auth_client.post('/api/v2/cas', json={
            'type': 'root', 'commonName': f'cross {uuid.uuid4().hex[:6]}', 'keyAlgo': 'EC', 'keySize': 256})
        return auth_client.post(f'/api/v2/cas/{ca["id"]}/cross-sign', json={
            'subject_ca_id': other.get_json()['data']['id'], 'validity_days': days})
    if name == 'reissue_same_key':
        days = value if unit == 'days' else value // 86400 + 1
        return auth_client.post(f'/api/v2/cas/{ca["id"]}/reissue-same-key', json={'validity_days': days})
    raise AssertionError(name)


DOORS = ['certificate', 'csr_sign', 'csr_bulk_sign', 'renew', 'template', 'ca', 'est', 'policy',
         'acme_profile', 'https', 'tsa_signer', 'cross_sign', 'reissue_same_key']


@pytest.mark.parametrize('door', DOORS)
@pytest.mark.parametrize('value,unit', [
    (10 ** 7, 'days'),
    (2 ** 63 - 1, 'days'),
    (2 ** 63 - 1, 'seconds'),
    ('past_end', 'days'),
    ('past_end', 'seconds'),
])
def test_an_end_past_9999_is_a_400_on_every_door(auth_client, create_ca, door, value, unit):
    if value == 'past_end':
        value = _past_end_days() if unit == 'days' else seconds_before_no_expiry()
    ca = create_ca(cn=f'497 door {uuid.uuid4().hex[:6]}')
    r = _door(door, auth_client, ca, value, unit)
    assert r.status_code == 400, (door, r.status_code, r.get_json())


def test_the_mtls_doors_read_the_same_rule():
    from services.mtls_enrollment import parse_validity_days
    assert parse_validity_days(20 * YEAR_DAYS) == 20 * YEAR_DAYS
    assert parse_validity_days(10 ** 7) is None and parse_validity_days(_past_end_days()) is None


def test_an_acme_profile_stored_past_the_bound_reads_as_the_default(app):
    from services.acme.profiles import DEFAULT_VALIDITY_DAYS, _sanitize
    with app.app_context():
        assert _sanitize('long', {'validity_days': 20 * YEAR_DAYS})['validity_days'] == 20 * YEAR_DAYS
        assert _sanitize('huge', {'validity_days': 10 ** 7})['validity_days'] == DEFAULT_VALIDITY_DAYS
