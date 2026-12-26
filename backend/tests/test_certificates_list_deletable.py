"""The certificate list says whether a revocation would be published: what a deletion of a valid one waits for (#450)."""
import uuid
from datetime import timedelta

import pytest

from models import CA, Certificate, db
from utils.datetime_utils import utc_now

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')


@pytest.fixture
def two_issuers(app):
    """A valid certificate of a CA UCM holds the key of, and one of a CA it only knows the certificate of."""
    tag = uuid.uuid4().hex[:8]
    ids = {}
    with app.app_context():
        for name, key in (('signing', 'k'), ('keyless', None)):
            ca = CA(refid=str(uuid.uuid4()), descr=f'{name}-{tag}', crt='Zm9v', prv=key, subject=f'CN={name}-{tag}')
            cert = Certificate(refid=str(uuid.uuid4()), descr=f'del-{tag}', subject_cn=f'del-{tag}', source='manual', crt='Zm9v',
                               caref=ca.refid, serial_number=f'{name}{tag}', valid_to=utc_now() + timedelta(days=30))
            db.session.add_all([ca, cert])
            db.session.flush()
            ids[name] = cert.id
        db.session.commit()
    return tag, ids


def test_the_list_agrees_with_the_bulk_deletion(auth_client, two_issuers):
    tag, ids = two_issuers
    rows = auth_client.get(f'/api/v2/certificates?search=del-{tag}').get_json()['data']
    assert {r['id']: r['revocation_published'] for r in rows} == {ids['signing']: True, ids['keyless']: False}
    # The dialog says of a selection what the detail says of each: whether an OCSP answer would carry it
    detail = {i: auth_client.get(f'/api/v2/certificates/{i}').get_json()['data']['ocsp_answers_revocation'] for i in ids.values()}
    assert {r['id']: r['ocsp_answers_revocation'] for r in rows} == detail == {ids['signing']: True, ids['keyless']: False}
    done = auth_client.post('/api/v2/certificates/bulk/delete', json={'ids': list(ids.values())}).get_json()['data']
    assert done['success'] == [ids['keyless']]
    assert [f['id'] for f in done['failed']] == [ids['signing']]
