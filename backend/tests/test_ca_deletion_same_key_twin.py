"""A CA record that shares the deleted CA's subject and key and stays publishes its revocations
(its CRL lists the records of the key): deleting the CA would drop them from that CRL before the
certificates expire (RFC 5280 §3.3, §5). Both deletions refuse it; a twin deleted with it does not."""
import base64
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from cryptography.hazmat.primitives.asymmetric import ec

from models import CA, db
from models.revoked_serial import RevokedSerial
from tests.test_backfill_cross_dupes import _cert, _row

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')

CAS = '/api/v2/cas'


@pytest.fixture
def twins(app):
    """make(twin_key=True, twin_under=False, external_crl=False): a CA and a same-key twin record,
    a revocation record under the CA; the twin holds the key (it signs) unless told otherwise."""
    made = []

    def make(twin_key=True, twin_under=False, external_crl=False, ca_under=False, twin_revoked=False,
             sisters=False):
        key = ec.generate_private_key(ec.SECP256R1())
        cn = f'Twin490 {uuid.uuid4().hex[:6]}'
        with app.app_context():
            parent = None
            if sisters:
                parent_key = ec.generate_private_key(ec.SECP256R1())
                parent = db.session.get(CA, _row(_cert(parent_key, f'{cn} parent'), parent_key))
                parent.descr = f'{cn} parent'
            ca_id = _row(_cert(key, cn), key)
            ca = db.session.get(CA, ca_id)
            twin_id = _row(_cert(key, cn), key if twin_key else None, caref=ca.refid if twin_under else None)
            twin = db.session.get(CA, twin_id)
            twin.descr = f'{cn} twin'
            if ca_under:
                ca.caref = twin.refid
            if parent is not None:
                ca.caref = twin.caref = parent.refid
                made.append(parent.id)
            if twin_revoked:
                db.session.add(RevokedSerial(caref=twin.refid, serial_number='0D0E0F', revoke_reason='keyCompromise',
                                             valid_to=datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=30)))
            db.session.add(RevokedSerial(caref=ca.refid, serial_number='0A1B2C', revoke_reason='keyCompromise',
                                         valid_to=datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=30)))
            if external_crl:
                from models.crl import CRLMetadata
                now = datetime.now(timezone.utc).replace(tzinfo=None)
                db.session.add(CRLMetadata(ca_id=twin_id, crl_number=1, this_update=now, next_update=now + timedelta(days=7),
                                           crl_pem='-----BEGIN X509 CRL-----\n-----END X509 CRL-----\n', crl_der=b'\x30\x00',
                                           is_external=True))
            db.session.commit()
            made.extend([twin_id, ca_id])
            return {'ca': ca_id, 'twin': twin_id, 'name': ca.descr, 'twin_name': twin.descr,
                    'parent': parent.id if parent else None, 'parent_name': parent.descr if parent else None}
    return make


def _exists(app, ca_id):
    with app.app_context():
        return db.session.get(CA, ca_id) is not None


@pytest.mark.parametrize('external_crl', [False, True], ids=['twin-signs', 'twin-external-crl'])
def test_the_cascade_refuses_while_a_twin_outside_publishes(app, auth_client, twins, external_crl):
    made = twins(twin_key=not external_crl, external_crl=external_crl)
    preview = auth_client.get(f"{CAS}/{made['ca']}/delete-tree").get_json()['data']
    assert preview['can_delete'] is False
    [blocker] = preview['blockers']
    assert blocker['reason'] == 'binding' and made['twin_name'] in blocker['message']
    r = auth_client.post(f"{CAS}/{made['ca']}/delete-tree", json={'confirm': made['name']})
    assert r.status_code == 409, r.data
    assert _exists(app, made['ca'])


def test_a_twin_inside_the_tree_goes_with_it(app, auth_client, twins):
    made = twins(twin_under=True)
    r = auth_client.post(f"{CAS}/{made['ca']}/delete-tree", json={'confirm': made['name']})
    assert r.status_code == 200, r.data
    assert not _exists(app, made['ca']) and not _exists(app, made['twin'])


def test_the_plain_delete_keeps_the_records_a_twin_publishes(app, auth_client, twins):
    made = twins()
    r = auth_client.delete(f"{CAS}/{made['ca']}")
    assert r.status_code == 409, r.data
    assert made['twin_name'] in r.get_json()['message']
    assert _exists(app, made['ca'])
    with app.app_context():
        ca = db.session.get(CA, made['ca'])
        assert RevokedSerial.query.filter_by(caref=ca.refid).count() == 1


def test_a_twin_that_publishes_nothing_does_not_hold_the_deletion(app, auth_client, twins):
    made = twins(twin_key=False)
    r = auth_client.delete(f"{CAS}/{made['ca']}")
    assert r.status_code == 204, r.data


def _message(auth_client, ca_id, tree):
    if tree:
        [blocker] = auth_client.get(f"{CAS}/{ca_id}/delete-tree").get_json()['data']['blockers']
        return blocker['message']
    r = auth_client.delete(f"{CAS}/{ca_id}")
    assert r.status_code == 409, r.data
    return r.get_json()['message']


@pytest.mark.parametrize('tree', [False, True], ids=['plain', 'cascade'])
def test_a_twin_alone_outside_is_deleted_first(auth_client, twins, tree):
    made = twins()
    message = _message(auth_client, made['ca'], tree)
    assert message.endswith('Delete that record first.'), message
    assert 'together' not in message and 'with what it issued:' not in message


def test_the_plain_delete_of_a_ca_above_its_twin_offers_its_tree(app, twins):
    from services.deletion_blockers import ca_deletion_blockers
    made = twins(twin_under=True)
    with app.app_context():
        messages = [b.message for b in ca_deletion_blockers(db.session.get(CA, made['ca']))]
    [message] = [m for m in messages if 'same subject and key' in m]
    assert message.endswith('Delete this CA with what it issued: that record goes with it.'), message


@pytest.mark.parametrize('tree', [False, True], ids=['plain', 'cascade'])
def test_a_ca_below_its_twin_goes_with_the_twins_tree(app, auth_client, twins, tree):
    made = twins(ca_under=True)
    message = _message(auth_client, made['ca'], tree)
    assert message.endswith(f"Delete {made['twin_name']} with what it issued: this CA goes with it."), message
    with app.app_context():
        twin_name = db.session.get(CA, made['twin']).descr
    r = auth_client.post(f"{CAS}/{made['twin']}/delete-tree", json={'confirm': twin_name})
    assert r.status_code == 200, r.data


@pytest.mark.parametrize('tree', [False, True], ids=['plain', 'cascade'])
def test_two_twins_that_hold_each_other_say_so(auth_client, twins, tree):
    made = twins(twin_revoked=True)
    message = _message(auth_client, made['ca'], tree)
    assert 'neither can be deleted while the other remains' in message, message
    assert 'Delete that record first' not in message


@pytest.mark.parametrize('tree', [False, True], ids=['plain', 'cascade'])
def test_sister_twins_that_hold_each_other_go_with_their_parent(app, auth_client, twins, tree):
    made = twins(twin_revoked=True, sisters=True)
    message = _message(auth_client, made['ca'], tree)
    assert message.endswith(f"Delete {made['parent_name']} with what it issued: both go with it."), message
    assert 'neither can be deleted' not in message
    r = auth_client.post(f"{CAS}/{made['parent']}/delete-tree", json={'confirm': made['parent_name']})
    assert r.status_code == 200, r.data
    assert not _exists(app, made['ca']) and not _exists(app, made['twin'])
