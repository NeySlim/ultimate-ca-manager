"""A certificate under a revoked CA (#479): its own state stands, its chain no longer validates
(RFC 5280 section 6). The detail and the list say so, the chain_revoked filter selects it and the
valid counters leave it out, the buckets still partitioning the total."""
import base64
import datetime
import json
import uuid

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from models import CA, Certificate, db
from tests.conftest import get_json
from utils.datetime_utils import utc_now

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')

CAS = '/api/v2/cas'
CERTS = '/api/v2/certificates'


def _post(client, path, body):
    return client.post(path, data=json.dumps(body), content_type='application/json')


def _data(client, path):
    r = client.get(path)
    assert r.status_code == 200, r.data
    return get_json(r)['data']


def _intermediate(client, root, cn):
    r = _post(client, CAS, {
        'type': 'intermediate', 'parentCAId': root['id'], 'commonName': cn, 'organization': 'Test Org',
        'country': 'US', 'keyType': 'RSA', 'keySize': 2048, 'validityYears': 5, 'hashAlgorithm': 'sha256'})
    assert r.status_code in (200, 201), r.data
    return get_json(r)['data']


def _row(client, cert_id, **params):
    """The certificate's row in the list, searched by its id among the matching ones."""
    query = '&'.join(f'{k}={v}' for k, v in params.items())
    rows = _data(client, f'{CERTS}?per_page=500&{query}')
    return next((r for r in rows if r['id'] == cert_id), None)


@pytest.fixture
def hierarchy(auth_client, create_ca, create_cert):
    """Root, intermediate and a TLS certificate the intermediate issued, nothing revoked yet."""
    tag = uuid.uuid4().hex[:6]
    root = create_ca(cn=f'Chain479 Root {tag}')
    sub = _intermediate(auth_client, root, f'Chain479 Sub {tag}')
    leaf = create_cert(cn=f'chain479-{tag}.example.com', ca_id=sub['id'])
    return root, sub, leaf


def _revoke_sub(client, sub):
    r = _post(client, f'{CAS}/{sub["id"]}/revoke', {'reason': 'cACompromise'})
    assert r.status_code == 200, r.data


class TestDetail:

    def test_a_sound_chain_names_no_revocation(self, auth_client, hierarchy):
        _, _, leaf = hierarchy
        chain = _data(auth_client, f'{CERTS}/{leaf["id"]}')['chain_status']
        assert chain['status'] == chain['completeness'] == 'complete'
        assert chain['revoked_ca'] is None
        assert [link['revoked'] for link in chain['chain']] == [False, False]

    def test_a_revoked_intermediate_fails_the_chain(self, auth_client, hierarchy):
        root, sub, leaf = hierarchy
        _revoke_sub(auth_client, sub)
        data = _data(auth_client, f'{CERTS}/{leaf["id"]}')
        chain = data['chain_status']
        assert chain['status'] == 'revoked'
        # On the issuing CA's own chain: renewal refuses it
        assert chain['own_chain'] is True
        # The path itself is still whole: the anchor is held
        assert chain['completeness'] == 'complete'
        culprit = chain['revoked_ca']
        assert culprit['id'] == sub['id'] and culprit['refid'] == sub['refid']
        assert culprit['name'] == sub['common_name']
        assert culprit['revoke_reason'] == 'cACompromise' and culprit['revoked_at']
        issuing, anchor = chain['chain']
        assert issuing['revoked'] is True and issuing['revoke_reason'] == 'cACompromise' and issuing['revoked_at']
        assert anchor['revoked'] is False and 'revoked_at' not in anchor
        # The certificate's own state does not change
        assert data['revoked'] is False and data['status'] == 'valid'

    def test_a_revoked_root_fails_the_chain_below_the_intermediate(self, app, auth_client, hierarchy):
        root, _, leaf = hierarchy
        with app.app_context():
            row = db.session.get(CA, root['id'])
            row.revoked, row.revoked_at, row.revoke_reason = True, utc_now(), 'keyCompromise'
            db.session.commit()
        chain = _data(auth_client, f'{CERTS}/{leaf["id"]}')['chain_status']
        assert chain['status'] == 'revoked'
        assert chain['revoked_ca']['refid'] == root['refid']
        assert chain['revoked_ca']['revoke_reason'] == 'keyCompromise'
        assert [link['revoked'] for link in chain['chain']] == [False, True]


class TestList:

    def test_the_row_carries_the_revocation_and_a_sound_row_none(self, auth_client, hierarchy, create_cert):
        _, sub, leaf = hierarchy
        other = create_cert(cn=f'chain479-sound-{uuid.uuid4().hex[:6]}.example.com')
        _revoke_sub(auth_client, sub)
        row = _row(auth_client, leaf['id'])
        assert row['chain_status']['status'] == 'revoked'
        assert row['chain_status']['revoked_ca']['refid'] == sub['refid']
        assert row['chain_status']['revoked_ca']['revoke_reason'] == 'cACompromise'
        assert row['chain_status']['own_chain'] is True
        assert row['status'] == 'valid' and row['revoked'] is False
        assert _row(auth_client, other['id'])['chain_status'] is None

    def test_filter_tabs_and_counters_agree(self, auth_client, hierarchy):
        _, sub, leaf = hierarchy
        before = _data(auth_client, f'{CERTS}/stats')
        dash_before = _data(auth_client, '/api/v2/dashboard/stats')
        assert _row(auth_client, leaf['id'], chain_revoked='true') is None
        assert _row(auth_client, leaf['id'], status='valid') is not None
        _revoke_sub(auth_client, sub)

        assert _row(auth_client, leaf['id'], chain_revoked='true') is not None
        assert _row(auth_client, leaf['id'], status='valid') is None
        assert _row(auth_client, leaf['id']) is not None  # still under « All »
        # false is no filter, as for the other flags; another word is refused
        assert _row(auth_client, leaf['id'], chain_revoked='false') is not None
        assert auth_client.get(f'{CERTS}?chain_revoked=maybe').status_code == 400

        after = _data(auth_client, f'{CERTS}/stats')
        assert after['total'] == before['total']
        assert after['valid'] == before['valid'] - 1
        assert after['chain_revoked'] == before['chain_revoked'] + 1
        r = auth_client.get(f'{CERTS}?chain_revoked=true&per_page=1')
        assert get_json(r)['meta']['total'] == after['chain_revoked']
        for stats in (before, after):
            assert sum(stats[k] for k in ('valid', 'expiring', 'expired', 'revoked', 'chain_revoked')) == stats['total']

        dash = _data(auth_client, '/api/v2/dashboard/stats')
        assert dash['valid'] == dash_before['valid'] - 1 == after['valid']
        assert dash['chain_revoked'] == after['chain_revoked']

    def test_an_expiring_certificate_moves_out_of_expiring(self, auth_client, hierarchy, create_cert):
        _, sub, _ = hierarchy
        soon = create_cert(cn=f'chain479-soon-{uuid.uuid4().hex[:6]}.example.com', ca_id=sub['id'], validity_days=10)
        assert _row(auth_client, soon['id'], status='expiring') is not None
        _revoke_sub(auth_client, sub)
        assert _row(auth_client, soon['id'], status='expiring') is None
        assert _row(auth_client, soon['id'], chain_revoked='true') is not None


# --- hand-built chains: a loop, a CA outside UCM, a certificate without caref

def _name(cn):
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])


def _sign(subject, subject_key, issuer, issuer_key, ca=True):
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(_name(subject)).issuer_name(_name(issuer))
            .public_key(subject_key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1)).not_valid_after(now + datetime.timedelta(days=200))
            .add_extension(x509.BasicConstraints(ca, None), critical=True)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(subject_key.public_key()), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(issuer_key.public_key()), critical=False)
            .sign(issuer_key, hashes.SHA256()))
    return base64.b64encode(cert.public_bytes(serialization.Encoding.PEM)).decode()


def _ca_row(subject, issuer, crt, caref=None, **extra):
    row = CA(refid=str(uuid.uuid4()), descr=subject, crt=crt, subject=f'CN={subject}', issuer=f'CN={issuer}',
             caref=caref, **extra)
    db.session.add(row)
    db.session.flush()
    return row


def _cert_row(cn, issuer, crt, caref=None):
    now = utc_now()
    row = Certificate(refid=str(uuid.uuid4()), descr=cn, crt=crt, subject=f'CN={cn}', subject_cn=cn,
                      issuer=f'CN={issuer}', caref=caref, valid_from=now - datetime.timedelta(days=1),
                      valid_to=now + datetime.timedelta(days=200), revoked=False, source='import')
    db.session.add(row)
    db.session.flush()
    return row


@pytest.fixture
def unlooped(app):
    """The CA ids a test links in a loop are unlinked after it: delete_ca refuses a CA with a child,
    so the module's cleanup would leave both rows to later files."""
    ids = []
    yield ids
    with app.app_context():
        CA.query.filter(CA.id.in_(ids)).update({CA.caref: None}, synchronize_session=False)
        db.session.commit()


class TestHandBuiltChains:

    def test_a_looping_chain_is_broken(self, app, auth_client, unlooped):
        tag = uuid.uuid4().hex[:6]
        ka, kb, kl = (ec.generate_private_key(ec.SECP256R1()) for _ in range(3))
        a, b = f'Loop479 A {tag}', f'Loop479 B {tag}'
        with app.app_context():
            # Each CA's certificate signed by the other's key: the walk up never ends
            row_a = _ca_row(a, b, _sign(a, ka, b, kb))
            row_b = _ca_row(b, a, _sign(b, kb, a, ka), caref=row_a.refid)
            row_a.caref = row_b.refid
            unlooped.extend((row_a.id, row_b.id))
            leaf = _cert_row(f'loop-{tag}.example.com', a, _sign(f'loop-{tag}.example.com', kl, a, ka, ca=False),
                             caref=row_a.refid)
            db.session.commit()
            leaf_id = leaf.id
        chain = _data(auth_client, f'{CERTS}/{leaf_id}')['chain_status']
        assert chain['status'] == 'broken' and chain['revoked_ca'] is None
        row = _row(auth_client, leaf_id)
        assert row['chain_status'] == {'status': 'broken', 'revoked_ca': None, 'own_chain': True}
        assert _row(auth_client, leaf_id, chain_revoked='true') is not None

    def test_a_ca_outside_ucm_names_no_revocation(self, app, auth_client, hierarchy):
        _revoke_sub(auth_client, hierarchy[1])
        tag = uuid.uuid4().hex[:6]
        kx, kl = ec.generate_private_key(ec.SECP256R1()), ec.generate_private_key(ec.SECP256R1())
        with app.app_context():
            leaf = _cert_row(f'ext-{tag}.example.com', f'External479 {tag}',
                             _sign(f'ext-{tag}.example.com', kl, f'External479 {tag}', kx, ca=False))
            db.session.commit()
            leaf_id = leaf.id
        chain = _data(auth_client, f'{CERTS}/{leaf_id}')['chain_status']
        assert chain['status'] == chain['completeness'] == 'incomplete'
        assert chain['revoked_ca'] is None and chain['chain'] == []
        assert _row(auth_client, leaf_id)['chain_status'] is None
        assert _row(auth_client, leaf_id, chain_revoked='true') is None
        # Without caref, still valid while another chain is revoked (no NULL out of NOT IN)
        assert _row(auth_client, leaf_id, status='valid') is not None

    def test_a_certificate_without_caref_under_a_revoked_ca(self, app, auth_client):
        """The detail finds the signer by its key for completeness only: the revocation is decided by
        caref, in the detail as in the list, so both agree."""
        tag = uuid.uuid4().hex[:6]
        kr, ks, kl = (ec.generate_private_key(ec.SECP256R1()) for _ in range(3))
        r, s = f'NoRef479 Root {tag}', f'NoRef479 Sub {tag}'
        with app.app_context():
            root = _ca_row(r, r, _sign(r, kr, r, kr))
            _ca_row(s, r, _sign(s, ks, r, kr), caref=root.refid, revoked=True, revoked_at=utc_now(),
                    revoke_reason='superseded')
            leaf = _cert_row(f'noref-{tag}.example.com', s, _sign(f'noref-{tag}.example.com', kl, s, ks, ca=False))
            db.session.commit()
            leaf_id = leaf.id
        chain = _data(auth_client, f'{CERTS}/{leaf_id}')['chain_status']
        assert chain['status'] == chain['completeness'] == 'partial'
        assert chain['revoked_ca'] is None
        # The signer's own state still shows on its link
        assert chain['chain'][0]['name'] == s and chain['chain'][0]['revoked'] is True
        # The list says the same: no chain revocation, the certificate stays valid
        assert _row(auth_client, leaf_id)['chain_status'] is None
        assert _row(auth_client, leaf_id, status='valid') is not None
        assert _row(auth_client, leaf_id, chain_revoked='true') is None


class TestCost:
    """The chain walks behind the buckets run on the primed caches: the statements of a request do
    not grow with the number of CAs."""

    @staticmethod
    def _statements(app, client, url):
        from sqlalchemy import event
        client.get(url)  # warm-up
        seen = []

        def listener(conn, cursor, statement, parameters, context, executemany):
            seen.append(statement)

        with app.app_context():
            engine = db.engine
        event.listen(engine, 'before_cursor_execute', listener)
        try:
            assert client.get(url).status_code == 200
        finally:
            event.remove(engine, 'before_cursor_execute', listener)
        return len(seen)

    @pytest.mark.parametrize('url', [f'{CERTS}/stats', '/api/v2/dashboard/stats', f'{CERTS}?status=valid'])
    def test_statements_do_not_grow_with_the_cas(self, app, auth_client, hierarchy, url):
        root = hierarchy[0]
        before = self._statements(app, auth_client, url)
        tag = uuid.uuid4().hex[:6]
        for i in range(4):
            _intermediate(auth_client, root, f'Cost479 {tag} {i}')
        after = self._statements(app, auth_client, url)
        assert after <= before + 1, (before, after)


class TestServedCrossCertificate:
    """The path presented follows the served cross-certificate (RFC 5280 section 6): a revoked CA on
    it fails the chain, in the detail as in the list, and is one of the links marked."""

    def test_a_revoked_cross_issuer_fails_the_served_chain(self, app, auth_client):
        from tests.fixtures.cross_world import build_world
        w = build_world(app, auth_client, served=True)
        with app.app_context():
            row = db.session.get(CA, w.a_id)
            row.revoked, row.revoked_at, row.revoke_reason = True, utc_now(), 'keyCompromise'
            refid_a = row.refid
            db.session.commit()
        chain = _data(auth_client, f'{CERTS}/{w.leaf_id}')['chain_status']
        assert chain['status'] == 'revoked'
        assert chain['revoked_ca']['refid'] == refid_a
        # Only on the served path: the issuing CA's own chain is sound, so renewal still works
        assert chain['own_chain'] is False
        marked = [link['name'] for link in chain['chain'] if link['revoked']]
        assert marked == [chain['revoked_ca']['name']]
        row = _row(auth_client, w.leaf_id)
        assert row['chain_status']['status'] == 'revoked'
        assert row['chain_status']['revoked_ca']['refid'] == refid_a
        assert row['chain_status']['own_chain'] is False
        assert _row(auth_client, w.leaf_id, chain_revoked='true') is not None


class TestScope:
    """revoked_ca names a CA out of the caller's read:cas scope by name, date and reason only."""

    def test_an_out_of_scope_ancestor_has_no_id(self, app, auth_client, hierarchy):
        from tests.ca_scope_support import World
        root, sub, leaf = hierarchy
        world = World(app)
        try:
            role = world.role(scoped=['read:cas', 'read:certificates'], ca_ids=[sub['id']])
            client, _ = world.login(world.user(custom_role=role))
            with app.app_context():
                row = db.session.get(CA, root['id'])
                row.revoked, row.revoked_at, row.revoke_reason = True, utc_now(), 'keyCompromise'
                db.session.commit()
            for culprit in (_data(client, f'{CERTS}/{leaf["id"]}')['chain_status']['revoked_ca'],
                            _row(client, leaf['id'])['chain_status']['revoked_ca']):
                assert culprit['id'] is None and culprit['refid'] is None
                assert culprit['name'] == root['common_name'] and culprit['revoke_reason'] == 'keyCompromise'
            # A holder on every CA still gets both
            culprit = _data(auth_client, f'{CERTS}/{leaf["id"]}')['chain_status']['revoked_ca']
            assert culprit['id'] == root['id'] and culprit['refid'] == root['refid']
        finally:
            world.clean()


class TestUserCertificates:
    """An mTLS certificate under a revoked CA cannot sign in: its row says so and the stats count it
    as chain_revoked, out of valid and expiring."""

    def test_row_filter_and_stats(self, app, auth_client, hierarchy):
        import hashlib
        from models import AuthCertificate, User
        _, sub, leaf = hierarchy
        with app.app_context():
            pem = base64.b64decode(db.session.get(Certificate, leaf['id']).crt)
            parsed = x509.load_pem_x509_certificate(pem)
            row = AuthCertificate(user_id=User.query.filter_by(username='admin').one().id, cert_pem=pem,
                                  cert_serial=str(parsed.serial_number), cert_subject=parsed.subject.rfc4514_string(),
                                  cert_fingerprint=hashlib.sha256(parsed.public_bytes(serialization.Encoding.DER)).hexdigest(),
                                  name='chain479')
            db.session.add(row)
            db.session.commit()
            auth_id = row.id
        try:
            def item(**params):
                query = '&'.join(f'{k}={v}' for k, v in params.items())
                items = _data(auth_client, f'/api/v2/user-certificates?per_page=100&{query}')['items']
                return next((i for i in items if i['id'] == auth_id), None)

            before = _data(auth_client, '/api/v2/user-certificates/stats')
            assert item()['chain_status'] is None
            _revoke_sub(auth_client, sub)
            got = item()
            assert got['chain_status']['status'] == 'revoked'
            assert got['chain_status']['revoked_ca']['refid'] == sub['refid']
            assert got['status'] == 'valid'  # its own state
            assert item(status='valid') is None and item(status='chain_revoked') is not None
            after = _data(auth_client, '/api/v2/user-certificates/stats')
            assert after['valid'] == before['valid'] - 1
            assert after['chain_revoked'] == before.get('chain_revoked', 0) + 1
            assert sum(after[k] for k in ('valid', 'expiring', 'expired', 'revoked', 'chain_revoked')) <= after['total']
        finally:
            with app.app_context():
                AuthCertificate.query.filter_by(id=auth_id).delete()
                db.session.commit()


class TestMetrics:

    @staticmethod
    def _gauge(app):
        import re
        from services.metrics_service import render_metrics
        with app.app_context():
            out = render_metrics()
        found = re.search(r'^ucm_certificates_chain_revoked (\d+)$', out, re.M)
        assert found, out
        return int(found.group(1))

    def test_the_gauge_counts_certificates_under_a_revoked_ca(self, app, auth_client, hierarchy):
        before = self._gauge(app)
        _revoke_sub(auth_client, hierarchy[1])
        assert self._gauge(app) == before + 1


class TestExpirationCalendar:
    """The overview's calendar counts what the list its link opens counts (#479)."""

    @staticmethod
    def _pair(client):
        horizon = _data(client, '/api/v2/dashboard/expirations?days=30')
        hint = horizon['filter_hint']
        params = [('status', s) for s in hint['status']] + [('expires_to', hint['expires_to']), ('per_page', 1)]
        r = client.get(CERTS, query_string=params)
        assert r.status_code == 200, r.data
        return horizon['total'], get_json(r)['meta']['total']

    def test_a_certificate_under_a_revoked_ca_leaves_both(self, auth_client, hierarchy, create_cert):
        _, sub, _ = hierarchy
        create_cert(cn=f'chain479-cal-{uuid.uuid4().hex[:6]}.example.com', ca_id=sub['id'], validity_days=10)
        days, listed = self._pair(auth_client)
        assert days == listed
        _revoke_sub(auth_client, sub)
        after_days, after_listed = self._pair(auth_client)
        assert after_listed == listed - 1
        assert after_days == after_listed
