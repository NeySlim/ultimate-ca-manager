"""A duration read at one clock and signed at a later one, a second or more apart: the end is
bounded or refused with a 400, never a 500, and a no-expiry request is never judged by two
readings of the clock (#497)."""
import base64
import json
import uuid
from datetime import timedelta
from unittest import mock

import pytest
from cryptography import x509

from models import CA, Certificate, db
from utils.validity import NO_EXPIRY_TEXT, seconds_before_no_expiry

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates', 'drop_new_config_rows')


def _forever_root(auth_client):
    r = auth_client.post('/api/v2/cas', json={'type': 'root', 'commonName': f'VC {uuid.uuid4().hex[:8]}',
                                              'keyAlgo': 'EC', 'keySize': 256, 'no_expiry': True})
    assert r.status_code == 201, r.get_json()
    return r.get_json()['data']


def _csr_id(auth_client):
    r = auth_client.post('/api/v2/csrs', json={'cn': f'vc-{uuid.uuid4().hex[:8]}.example.test'})
    assert r.status_code == 201, r.get_json()
    return r.get_json()['data']['id']


def _trunk_clock_ahead(seconds):
    """The signing trunk reads a clock *seconds* ahead of the route's."""
    from utils.datetime_utils import utc_now
    return mock.patch('services.trust_store.csr_operations_mixin.utc_now',
                      lambda: utc_now() + timedelta(seconds=seconds))


class TestCsrSignedAtALaterClock:
    def test_sign_answers_400_not_500(self, app, auth_client):
        ca = _forever_root(auth_client)
        csr_id = _csr_id(auth_client)
        with _trunk_clock_ahead(30):
            r = auth_client.post(f'/api/v2/csrs/{csr_id}/sign', json={
                'ca_id': ca['id'], 'validity_seconds': seconds_before_no_expiry() - 5})
        assert r.status_code == 400, r.get_json()
        assert NO_EXPIRY_TEXT in r.get_json()['message']
        with app.app_context():
            assert not db.session.get(Certificate, csr_id).crt

    def test_bulk_sign_names_the_bound(self, auth_client):
        ca = _forever_root(auth_client)
        csr_id = _csr_id(auth_client)
        with _trunk_clock_ahead(30):
            r = auth_client.post('/api/v2/csrs/bulk/sign', json={
                'ids': [csr_id], 'ca_id': ca['id'], 'validity_seconds': seconds_before_no_expiry() - 5})
        assert r.status_code == 200, r.get_json()
        failed = r.get_json()['data']['failed']
        assert [f['id'] for f in failed] == [csr_id] and NO_EXPIRY_TEXT in failed[0]['error'], failed
