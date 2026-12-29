"""A protocol renewal and an in-place renewal of one certificate never deadlock.

Both lock the certificate row before the CA row (its issuance counter), so the
second one waits for the first instead of each holding what the other needs; the
one that waited finds the certificate renewed meanwhile and stores nothing.
"""
import os
import threading
import time
import uuid

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from models import CA, Certificate, db
from tests.test_crl_number_monotonic import _authority, _ca_row

_PG_URL = os.environ.get('UCM_TEST_PG_URL')
pytestmark = [pytest.mark.postgres,
              pytest.mark.skipif(not _PG_URL, reason='UCM_TEST_PG_URL not set')]


def _csr(name):
    key = ec.generate_private_key(ec.SECP256R1())
    return (x509.CertificateSigningRequestBuilder()
            .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)]))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(name)]), critical=False)
            .sign(key, hashes.SHA256()))


def _own_session(url):
    engine = create_engine(url, pool_size=1, max_overflow=0)
    db.session.registry.set(Session(bind=engine))
    pid = db.session.execute(text('SELECT pg_backend_pid()')).scalar()
    db.session.commit()
    return engine, pid


def _waits_on_a_lock(url, pid, timeout=15):
    probe = create_engine(url, pool_size=1, max_overflow=0)
    try:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            with probe.connect() as c:
                if c.execute(text("SELECT wait_event_type FROM pg_stat_activity WHERE pid = :p"),
                             {'p': pid}).scalar() == 'Lock':
                    return True
            time.sleep(0.05)
        return False
    finally:
        probe.dispose()


def _live_beside_previous(row):
    """The certificates of the CA in use, once the version the renewal of *row* replaced is told apart."""
    others = Certificate.query.filter(Certificate.caref == row.caref, Certificate.id != row.id).all()
    [previous] = [c for c in others if c.version_of_id == row.id]
    assert previous.archived and previous.crt != row.crt
    return len(others)  # row itself in place of its previous version


def test_a_protocol_renewal_waiting_on_an_in_place_one_is_refused(app, monkeypatch):
    """The protocol side waits on the row, then finds it renewed: nothing archived, nothing counted."""
    from services.ca import CAService
    from services.cert import renewal
    from tests.test_backup_cross_installation import _bound_to
    from tests.test_restore_reference_resolution_pg import _a_schema_of_our_own

    schema = f'renewal_order_{uuid.uuid4().hex[:6]}'
    with _a_schema_of_our_own(schema) as url, _bound_to(app, url, is_postgresql=True):
        with app.app_context():
            ca = _ca_row(*_authority())
            ca_id = ca.id
            from services.cert_service import CertificateService
            cert_id = CertificateService.create_certificate(
                descr='both', caref=ca.refid, dn={'CN': 'both.example.test'},
                key_type='prime256v1', validity_days=30).id
            db.session.remove()

        holds, release = threading.Event(), threading.Event()
        errors, pids = [], {}
        recorded = renewal._record_scts

        def pause_holding_the_row(*args):
            recorded(*args)
            if threading.current_thread().name == 'in-place':
                holds.set()
                release.wait(30)
        monkeypatch.setattr(renewal, '_record_scts', pause_holding_the_row)

        def in_place():
            with app.app_context():
                engine, pids['in-place'] = _own_session(url)
                try:
                    renewal.renew_certificate_in_place(db.session.get(Certificate, cert_id),
                                                       db.session.get(CA, ca_id))
                except Exception as exc:  # noqa: BLE001
                    errors.append(('in-place', repr(exc)))
                finally:
                    holds.set()
                    db.session.remove()
                    engine.dispose()

        def protocol():
            with app.app_context():
                engine, pids['protocol'] = _own_session(url)
                try:
                    row = db.session.get(Certificate, cert_id)
                    CAService.sign_csr_from_crypto(db.session.get(CA, ca_id),
                                                   _csr('both.example.test'), validity_days=30,
                                                   source='test-renewal', supersedes=row)
                except Exception as exc:  # noqa: BLE001
                    errors.append(('protocol', repr(exc)))
                finally:
                    db.session.remove()
                    engine.dispose()

        a = threading.Thread(target=in_place, name='in-place')
        a.start()
        assert holds.wait(30)
        b = threading.Thread(target=protocol, name='protocol')
        b.start()
        # The protocol side blocks on a row the in-place side holds, then that one goes on
        blocked = _waits_on_a_lock(url, _pid_of(pids, 'protocol'))
        release.set()
        a.join(60)
        b.join(60)

        with app.app_context():
            count = db.session.get(CA, ca_id).serial
            row = db.session.get(Certificate, cert_id)
            archived, live = row.archived, _live_beside_previous(row)
            db.session.remove()
    assert blocked, errors
    assert [(name, 'AlreadySuperseded' in error) for name, error in errors] == [('protocol', True)]
    # Created, then renewed in place once; the protocol certificate was never stored
    assert (count, archived, live) == (2, False, 1)


def _pid_of(pids, name, timeout=10):
    deadline = time.monotonic() + timeout
    while name not in pids and time.monotonic() < deadline:
        time.sleep(0.02)
    return pids[name]


def _done_or_waiting(url, pids, name, thread, timeout=15):
    """True once *thread* has finished or waits on a row lock."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not thread.is_alive():
            return True
        if name in pids and _waits_on_a_lock(url, pids[name], timeout=0.2):
            return True
    return False


def test_in_place_renewal_of_a_pair_and_a_protocol_renewal_of_b_do_not_deadlock(app, monkeypatch):
    """The pair locks A then B; the protocol renewal of B locks B then the CA row.
    The CA row must come after both members, or the two wait on each other."""
    from services.ca import CAService
    from services.cert import renewal
    from services.cert_service import CertificateService
    from tests.test_backup_cross_installation import _bound_to
    from tests.test_restore_reference_resolution_pg import _a_schema_of_our_own

    schema = f'renewal_pair_{uuid.uuid4().hex[:6]}'
    with _a_schema_of_our_own(schema) as url, _bound_to(app, url, is_postgresql=True):
        with app.app_context():
            ca = _ca_row(*_authority())
            ca_id = ca.id
            a, b = (CertificateService.create_certificate(
                descr=n, caref=ca.refid, dn={'CN': f'{n}.example.test'},
                key_type='prime256v1', validity_days=30) for n in ('pair-a', 'pair-b'))
            a.related_certificate_id, b.related_certificate_id = b.id, a.id
            a_id, b_id = a.id, b.id
            db.session.commit()
            db.session.remove()

        holds, release = threading.Event(), threading.Event()
        errors, pids, rereads = [], {}, []
        reread = renewal._reread

        def pause_before_the_second_member(*args):
            if threading.current_thread().name == 'in-place':
                rereads.append(args[0].id)
                if len(rereads) == 2:
                    holds.set()
                    release.wait(30)
            return reread(*args)
        monkeypatch.setattr(renewal, '_reread', pause_before_the_second_member)

        def in_place():
            with app.app_context():
                engine, pids['in-place'] = _own_session(url)
                try:
                    renewal.renew_certificate_in_place(db.session.get(Certificate, a_id),
                                                       db.session.get(CA, ca_id))
                except Exception as exc:  # noqa: BLE001
                    errors.append(('in-place', repr(exc)))
                finally:
                    holds.set()
                    db.session.remove()
                    engine.dispose()

        def protocol():
            with app.app_context():
                engine, pids['protocol'] = _own_session(url)
                try:
                    row = db.session.get(Certificate, b_id)
                    CAService.sign_csr_from_crypto(db.session.get(CA, ca_id),
                                                   _csr('pair-b.example.test'), validity_days=30,
                                                   source='test-renewal', supersedes=row)
                except Exception as exc:  # noqa: BLE001
                    errors.append(('protocol', repr(exc)))
                finally:
                    db.session.remove()
                    engine.dispose()

        t_a = threading.Thread(target=in_place, name='in-place')
        t_a.start()
        assert holds.wait(30)
        t_b = threading.Thread(target=protocol, name='protocol')
        t_b.start()
        settled = _done_or_waiting(url, pids, 'protocol', t_b)
        release.set()
        t_a.join(60)
        t_b.join(60)

        with app.app_context():
            count = db.session.get(CA, ca_id).serial
            db.session.remove()
    assert settled
    assert rereads == [a_id, b_id]
    # B archived by its protocol renewal meanwhile: the pair is refused, nothing revived
    assert [(name, f'Related certificate {b_id}: Certificate was renewed by another request'
             in error) for name, error in errors] == [('in-place', True)]
    assert count == 3


def test_the_responder_task_waiting_on_an_in_place_renewal_leaves_the_renewed_row(app, monkeypatch):
    """The in-place renewal locks the responder row then the CA row; the responder
    task waits on that row, then finds it renewed and leaves it as it is."""
    from datetime import timedelta

    from models import SystemConfig
    from services.cert import renewal
    from services.cert_service import CertificateService
    from services.ocsp_responder_renewal import run_ocsp_responder_renewal
    from tests.test_backup_cross_installation import _bound_to
    from tests.test_restore_reference_resolution_pg import _a_schema_of_our_own
    from utils.datetime_utils import utc_now

    schema = f'renewal_responder_{uuid.uuid4().hex[:6]}'
    with _a_schema_of_our_own(schema) as url, _bound_to(app, url, is_postgresql=True):
        with app.app_context():
            ca = _ca_row(*_authority())
            ca_id = ca.id
            row = CertificateService.create_certificate(
                descr='responder', caref=ca.refid, dn={'CN': 'responder.example.test'},
                key_type='prime256v1', validity_days=30)
            row.valid_to = utc_now() + timedelta(hours=1)
            cert_id = row.id
            db.session.add(SystemConfig(key=f'ocsp_responder_cert_{ca_id}', value=str(cert_id)))
            db.session.commit()
            db.session.remove()

        holds, release = threading.Event(), threading.Event()
        errors, pids, stats = [], {}, {}
        recorded = renewal._record_scts

        def pause_holding_the_row(*args):
            recorded(*args)
            if threading.current_thread().name == 'in-place':
                holds.set()
                release.wait(30)
        monkeypatch.setattr(renewal, '_record_scts', pause_holding_the_row)

        def in_place():
            with app.app_context():
                engine, pids['in-place'] = _own_session(url)
                try:
                    renewal.renew_certificate_in_place(db.session.get(Certificate, cert_id),
                                                       db.session.get(CA, ca_id))
                except Exception as exc:  # noqa: BLE001
                    errors.append(('in-place', repr(exc)))
                finally:
                    holds.set()
                    db.session.remove()
                    engine.dispose()

        def responder_task():
            with app.app_context():
                engine, pids['responder'] = _own_session(url)
                try:
                    stats.update(run_ocsp_responder_renewal())
                finally:
                    db.session.remove()
                    engine.dispose()

        t_a = threading.Thread(target=in_place, name='in-place')
        t_a.start()
        assert holds.wait(30)
        t_b = threading.Thread(target=responder_task, name='responder')
        t_b.start()
        # The task waits on the row the in-place renewal holds, then that one goes on
        blocked = _waits_on_a_lock(url, _pid_of(pids, 'responder'))
        release.set()
        t_a.join(60)
        t_b.join(60)

        with app.app_context():
            count = db.session.get(CA, ca_id).serial
            row = db.session.get(Certificate, cert_id)
            archived, live = row.archived, _live_beside_previous(row)
            binding = SystemConfig.query.filter_by(key=f'ocsp_responder_cert_{ca_id}').one().value
            db.session.remove()
    assert blocked
    assert errors == []
    assert (stats.get('renewed'), stats.get('failed'), stats.get('skipped')) == (0, 0, 1)
    assert (count, archived, live, binding) == (2, False, 1, str(cert_id))


def _race_with_an_in_place_renewal(app, url, monkeypatch, held_id, ca_id, other):
    """Renew *held_id* in place, paused while it holds that row, and run *other* meanwhile.
    Returns (other waited on a lock, errors); a lock-order inversion is a deadlock error."""
    from services.cert import renewal
    holds, release = threading.Event(), threading.Event()
    errors, pids = [], {}
    recorded = renewal._record_scts

    def pause_holding_the_row(*args):
        recorded(*args)
        if threading.current_thread().name == 'in-place':
            holds.set()
            release.wait(30)
    monkeypatch.setattr(renewal, '_record_scts', pause_holding_the_row)

    def run(name, work):
        with app.app_context():
            engine, pids[name] = _own_session(url)
            try:
                work()
            except Exception as exc:  # noqa: BLE001
                errors.append((name, repr(exc)))
            finally:
                holds.set()
                db.session.remove()
                engine.dispose()

    t_a = threading.Thread(target=run, name='in-place', args=('in-place', lambda: (
        renewal.renew_certificate_in_place(db.session.get(Certificate, held_id),
                                           db.session.get(CA, ca_id)))))
    t_a.start()
    assert holds.wait(30)
    t_b = threading.Thread(target=run, name='other', args=('other', other))
    t_b.start()
    blocked = _waits_on_a_lock(url, _pid_of(pids, 'other'))
    release.set()
    t_a.join(60)
    t_b.join(60)
    return blocked, errors


def _a_with_its_key(ca, name):
    from cryptography.hazmat.primitives import serialization
    from services.cert_service import CertificateService
    from utils.key_codec import load_pem_bytes
    row = CertificateService.create_certificate(
        descr=name, caref=ca.refid, dn={'CN': f'{name}.example.test'},
        san_dns=[f'{name}.example.test'], key_type='prime256v1', validity_days=30)
    import base64
    cert = x509.load_pem_x509_certificate(base64.b64decode(row.crt))
    key = serialization.load_pem_private_key(load_pem_bytes(row.prv, context='test'), None)
    return row.id, cert, key


def _csr_naming_a(cert_a, key_a):
    from utils import related_cert
    key_b = ec.generate_private_key(ec.SECP256R1())
    csr = (x509.CertificateSigningRequestBuilder().subject_name(cert_a.subject)
           .add_extension(cert_a.extensions.get_extension_for_class(x509.SubjectAlternativeName).value,
                          critical=False)
           .sign(key_b, hashes.SHA256()))
    request = related_cert.build_request(cert_a, key_a, related_cert.data_url_for([cert_a]))
    return related_cert.csr_with_request(csr, key_b, request)


def test_a_protocol_issuance_naming_a_and_an_in_place_renewal_of_a_do_not_deadlock(app, monkeypatch):
    """The issuance of B writes A's link back: that row is locked before the CA row, and
    an A renewed while B waited is refused."""
    from services.ca import CAService
    from tests.test_backup_cross_installation import _bound_to
    from tests.test_restore_reference_resolution_pg import _a_schema_of_our_own

    with _a_schema_of_our_own(f'related_protocol_{uuid.uuid4().hex[:6]}') as url, \
            _bound_to(app, url, is_postgresql=True):
        with app.app_context():
            ca = _ca_row(*_authority())
            ca_id = ca.id
            a_id, cert_a, key_a = _a_with_its_key(ca, 'related-a')
            db.session.remove()
        csr = _csr_naming_a(cert_a, key_a)

        blocked, errors = _race_with_an_in_place_renewal(
            app, url, monkeypatch, a_id, ca_id, lambda: CAService.sign_csr_from_crypto(
                db.session.get(CA, ca_id), csr, validity_days=30, source='est'))

        with app.app_context():
            count = db.session.get(CA, ca_id).serial
            a_link = db.session.get(Certificate, a_id).related_certificate_id
            db.session.remove()
    assert blocked, errors
    # A renewed while B waited: B's extension hashes the old A, so no B and no link
    assert [(name, 'not held by this instance' in error) for name, error in errors] == [('other', True)]
    assert (count, a_link) == (2, None)


def test_a_signed_csr_naming_a_and_an_in_place_renewal_of_a_do_not_deadlock(app, monkeypatch):
    """Signing a stored CSR that names A locks A before the CA row; a renewed A is refused."""
    from cryptography.hazmat.primitives import serialization
    from services.cert_service import CertificateService
    from tests.test_backup_cross_installation import _bound_to
    from tests.test_restore_reference_resolution_pg import _a_schema_of_our_own

    with _a_schema_of_our_own(f'related_csr_{uuid.uuid4().hex[:6]}') as url, \
            _bound_to(app, url, is_postgresql=True):
        with app.app_context():
            ca = _ca_row(*_authority())
            ca_id, ca_refid = ca.id, ca.refid
            a_id, cert_a, key_a = _a_with_its_key(ca, 'related-a')
            pending = Certificate(refid=uuid.uuid4().hex[:8], descr='related-b',
                                  csr=_csr_naming_a(cert_a, key_a).public_bytes(
                                      serialization.Encoding.PEM).decode())
            db.session.add(pending)
            db.session.commit()
            csr_id = pending.id
            db.session.remove()

        blocked, errors = _race_with_an_in_place_renewal(
            app, url, monkeypatch, a_id, ca_id, lambda: CertificateService.sign_csr(
                cert_id=csr_id, caref=ca_refid, validity_days=30))

        with app.app_context():
            count = db.session.get(CA, ca_id).serial
            a_link = db.session.get(Certificate, a_id).related_certificate_id
            db.session.remove()
    assert blocked, errors
    # A renewed while B waited: B's extension hashes the old A, so no B and no link
    assert [(name, 'not held by this instance' in error) for name, error in errors] == [('other', True)]
    assert (count, a_link) == (2, None)


def test_a_renewal_that_unlinks_a_row_and_its_in_place_renewal_do_not_deadlock(app, monkeypatch):
    """R renewed alone unlinks the row P that names it: P is locked before the CA row,
    or R holds the CA row while P's own renewal holds P and waits for it."""
    from services.cert import renewal
    from services.cert_service import CertificateService
    from tests.test_backup_cross_installation import _bound_to
    from tests.test_restore_reference_resolution_pg import _a_schema_of_our_own

    with _a_schema_of_our_own(f'related_unlink_{uuid.uuid4().hex[:6]}') as url, \
            _bound_to(app, url, is_postgresql=True):
        with app.app_context():
            ca = _ca_row(*_authority())
            ca_id = ca.id
            r, p = (CertificateService.create_certificate(
                descr=n, caref=ca.refid, dn={'CN': f'{n}.example.test'},
                key_type='prime256v1', validity_days=30) for n in ('named-r', 'naming-p'))
            p.related_certificate_id = r.id
            r_id, p_id = r.id, p.id
            db.session.commit()
            db.session.remove()

        blocked, errors = _race_with_an_in_place_renewal(
            app, url, monkeypatch, p_id, ca_id, lambda: renewal.renew_certificate_in_place(
                db.session.get(Certificate, r_id), db.session.get(CA, ca_id)))

        with app.app_context():
            count = db.session.get(CA, ca_id).serial
            db.session.remove()
    assert blocked, errors
    assert errors == []
    assert count == 4


def test_two_pairs_with_crossed_cas_renewed_together_do_not_deadlock(app, monkeypatch):
    """Pair 1 has A under X and B under Y, pair 2 the reverse: each transaction takes
    the CA rows by id, not in member order, or each holds the counter the other needs."""
    from services.cert import renewal
    from services.cert_service import CertificateService
    from tests.test_backup_cross_installation import _bound_to
    from tests.test_restore_reference_resolution_pg import _a_schema_of_our_own

    with _a_schema_of_our_own(f'crossed_pairs_{uuid.uuid4().hex[:6]}') as url, \
            _bound_to(app, url, is_postgresql=True):
        with app.app_context():
            x, y = _ca_row(*_authority()), _ca_row(*_authority())
            ids = {}
            for pair, (first, second) in (('p1', (x, y)), ('p2', (y, x))):
                a, b = (CertificateService.create_certificate(
                    descr=f'{pair}-{m}', caref=ca.refid, dn={'CN': f'{pair}-{m}.example.test'},
                    key_type='prime256v1', validity_days=30)
                    for m, ca in (('a', first), ('b', second)))
                a.related_certificate_id, b.related_certificate_id = b.id, a.id
                ids[pair] = a.id
            x_id, y_id = x.id, y.id
            db.session.commit()
            db.session.remove()

        counted, release = {'p1': threading.Event(), 'p2': threading.Event()}, threading.Event()
        errors, pids = [], {}
        count_under = renewal.next_ca_serial

        def pause_after_the_first_count(ca):
            value = count_under(ca)
            name = threading.current_thread().name
            if name in counted and not counted[name].is_set():
                counted[name].set()
                release.wait(30)
            return value
        monkeypatch.setattr(renewal, 'next_ca_serial', pause_after_the_first_count)

        def run(name):
            with app.app_context():
                engine, pids[name] = _own_session(url)
                try:
                    renewal.renew_certificate_in_place(db.session.get(Certificate, ids[name]))
                except Exception as exc:  # noqa: BLE001
                    errors.append((name, repr(exc)))
                finally:
                    counted[name].set()
                    db.session.remove()
                    engine.dispose()

        t1 = threading.Thread(target=run, args=('p1',), name='p1')
        t1.start()
        assert counted['p1'].wait(30)
        t2 = threading.Thread(target=run, args=('p2',), name='p2')
        t2.start()
        # Pair 2 either took its first counter too or waits on the one pair 1 holds
        deadline = time.monotonic() + 15
        while not counted['p2'].is_set() and time.monotonic() < deadline:
            if 'p2' in pids and _waits_on_a_lock(url, pids['p2'], timeout=0.2):
                break
        release.set()
        t1.join(60)
        t2.join(60)

        with app.app_context():
            counts = (db.session.get(CA, x_id).serial, db.session.get(CA, y_id).serial)
            db.session.remove()
    assert errors == []
    # Each CA: two issuances, then one renewal per pair
    assert counts == (4, 4)


def test_an_in_place_renewal_waiting_on_a_protocol_renewal_is_refused(app, monkeypatch):
    """The protocol side archives the row and stores its successor; the in-place side,
    which waited on that row, finds it archived and leaves it so: one live certificate."""
    from services.ca import CAService
    from services.cert import related_pair, renewal
    from services.cert_service import CertificateService
    from tests.test_backup_cross_installation import _bound_to
    from tests.test_restore_reference_resolution_pg import _a_schema_of_our_own

    with _a_schema_of_our_own(f'renewal_archived_{uuid.uuid4().hex[:6]}') as url, \
            _bound_to(app, url, is_postgresql=True):
        with app.app_context():
            ca = _ca_row(*_authority())
            ca_id = ca.id
            cert_id = CertificateService.create_certificate(
                descr='claimed', caref=ca.refid, dn={'CN': 'claimed.example.test'},
                key_type='prime256v1', validity_days=30).id
            db.session.remove()

        holds, release = threading.Event(), threading.Event()
        errors, pids = [], {}
        link = related_pair.link_issued

        def pause_holding_the_row(*args):
            link(*args)
            if threading.current_thread().name == 'protocol':
                holds.set()
                release.wait(30)
        monkeypatch.setattr(related_pair, 'link_issued', pause_holding_the_row)

        def run(name, work):
            with app.app_context():
                engine, pids[name] = _own_session(url)
                try:
                    work()
                except Exception as exc:  # noqa: BLE001
                    errors.append((name, repr(exc)))
                finally:
                    holds.set()
                    db.session.remove()
                    engine.dispose()

        t_p = threading.Thread(target=run, name='protocol', args=('protocol', lambda: (
            CAService.sign_csr_from_crypto(db.session.get(CA, ca_id), _csr('claimed.example.test'),
                                           validity_days=30, source='test-renewal',
                                           supersedes=db.session.get(Certificate, cert_id)))))
        t_p.start()
        assert holds.wait(30)
        t_i = threading.Thread(target=run, name='in-place', args=('in-place', lambda: (
            renewal.renew_certificate_in_place(db.session.get(Certificate, cert_id),
                                               db.session.get(CA, ca_id)))))
        t_i.start()
        blocked = _waits_on_a_lock(url, _pid_of(pids, 'in-place'))
        release.set()
        t_p.join(60)
        t_i.join(60)

        with app.app_context():
            count = db.session.get(CA, ca_id).serial
            row = db.session.get(Certificate, cert_id)
            archived = row.archived
            live = Certificate.query.filter_by(caref=row.caref).filter(
                Certificate.archived.isnot(True)).count()
            db.session.remove()
    assert blocked, errors
    assert [(name, 'renewed by another request' in error) for name, error in errors] == \
        [('in-place', True)]
    # Created, then renewed by the protocol once; the in-place side stored nothing
    assert (count, archived, live) == (2, True, 1)


def test_a_protocol_renewal_of_b_naming_a_and_an_in_place_renewal_of_a_do_not_deadlock(
        app, monkeypatch):
    """A renewed alone unlinks its device-held B; the protocol renewal of B naming A locks A
    before archiving B, so both take A then B and the second one waits."""
    from services.ca import CAService
    from tests.test_backup_cross_installation import _bound_to
    from tests.test_restore_reference_resolution_pg import _a_schema_of_our_own

    with _a_schema_of_our_own(f'related_superseded_{uuid.uuid4().hex[:6]}') as url, \
            _bound_to(app, url, is_postgresql=True):
        with app.app_context():
            ca = _ca_row(*_authority())
            ca_id = ca.id
            a_id, cert_a, key_a = _a_with_its_key(ca, 'paired-a')
            b_id = _a_with_its_key(ca, 'paired-b')[0]
            a_row, b_row = db.session.get(Certificate, a_id), db.session.get(Certificate, b_id)
            a_row.related_certificate_id, b_row.related_certificate_id = b_id, a_id
            b_row.prv = None  # enrolled by a device: A renews alone
            db.session.commit()
            db.session.remove()
        csr = _csr_naming_a(cert_a, key_a)

        blocked, errors = _race_with_an_in_place_renewal(
            app, url, monkeypatch, a_id, ca_id, lambda: CAService.sign_csr_from_crypto(
                db.session.get(CA, ca_id), csr, validity_days=30, source='est-renewal',
                supersedes=db.session.get(Certificate, b_id)))

        with app.app_context():
            count = db.session.get(CA, ca_id).serial
            b_archived = db.session.get(Certificate, b_id).archived
            db.session.remove()
    assert blocked, errors
    # A renewed while the protocol side waited: B is refused and stays live
    assert [(name, 'not held by this instance' in error) for name, error in errors] == [('other', True)]
    assert (count, bool(b_archived)) == (3, False)


def test_two_protocol_renewals_of_a_bound_row_move_its_bindings_once(app):
    """The binding follows the renewal that won, in its commit; the HTTPS binding needs a
    key the protocol renewal leaves with the client, so it stays on the old row."""
    from models import DeployBinding, DeployTarget, SystemConfig
    from services.ca import CAService
    from services.https_binding import BOUND_REFID_KEY
    from tests.test_backup_cross_installation import _bound_to
    from tests.test_restore_reference_resolution_pg import _a_schema_of_our_own

    schema = f'renewal_bind_{uuid.uuid4().hex[:6]}'
    with _a_schema_of_our_own(schema) as url, _bound_to(app, url, is_postgresql=True):
        with app.app_context():
            ca = _ca_row(*_authority())
            ca_id = ca.id
            from services.cert_service import CertificateService
            row = CertificateService.create_certificate(
                descr='bound', caref=ca.refid, dn={'CN': 'bound.example.test'},
                key_type='prime256v1', validity_days=30)
            target = DeployTarget(name='bound', host='h.example.test', username='u', private_key='k')
            db.session.add(target)
            db.session.flush()
            binding = DeployBinding(target_id=target.id, certificate_id=row.id, cert_path='/srv/c.pem')
            db.session.add_all([binding, SystemConfig(key=BOUND_REFID_KEY, value=row.refid)])
            db.session.commit()
            cert_id, binding_id, old_refid = row.id, binding.id, row.refid
            db.session.remove()

        start, errors, stored = threading.Barrier(2), [], []

        def renew(name):
            with app.app_context():
                engine, _pid = _own_session(url)
                try:
                    start.wait(10)
                    _pem, serial = CAService.sign_csr_from_crypto(
                        db.session.get(CA, ca_id), _csr('bound.example.test'), validity_days=30,
                        source='est', supersedes=db.session.get(Certificate, cert_id))
                    stored.append(str(int(serial, 16)))
                except Exception as exc:  # noqa: BLE001
                    errors.append(repr(exc))
                finally:
                    db.session.remove()
                    engine.dispose()

        threads = [threading.Thread(target=renew, args=(n,)) for n in ('one', 'two')]
        for t in threads:
            t.start()
        for t in threads:
            t.join(60)

        with app.app_context():
            winner = Certificate.query.filter_by(serial_number=stored[0]).one() if stored else None
            bound_to = db.session.get(DeployBinding, binding_id).certificate_id
            https = SystemConfig.query.filter_by(key=BOUND_REFID_KEY).one().value
            result = (winner.id, old_refid) if winner else (None, None)
            db.session.remove()
    assert len(stored) == 1 and len(errors) == 1 and 'AlreadySuperseded' in errors[0], errors
    assert (bound_to, https) == result


def test_an_in_place_renewal_and_the_merge_of_its_ca_record_do_not_deadlock(app, monkeypatch):
    """The SKI/AKI repair merges a duplicate CA record into its keeper and moves the duplicate's
    certificates; a renewal under the duplicate locks its certificate row, then the CA rows. The
    merge locks those certificate rows before any CA row, so it waits instead of each holding
    what the other needs: the renewal is stored and the merge done."""
    from services.cert_service import CertificateService
    from tests.test_backup_cross_installation import _bound_to
    from tests.test_restore_reference_resolution_pg import _a_schema_of_our_own

    schema = f'renewal_merge_{uuid.uuid4().hex[:6]}'
    with _a_schema_of_our_own(schema) as url, _bound_to(app, url, is_postgresql=True):
        with app.app_context():
            key, cert = _authority()
            keeper = _ca_row(key, cert)
            dupe = _ca_row(key, cert)
            dupe.descr = 'merged record, renamed keeper'
            ski = cert.extensions.get_extension_for_class(x509.SubjectKeyIdentifier).value.digest
            for row in (keeper, dupe):
                row.enforce_unique_subject = True
                row.ski = ski.hex(':').upper()  # filled already: the repair goes to the merge
                row.cdp_enabled = False  # no CRL signed after the renewal under the record merged
            db.session.commit()
            keeper_id, dupe_id, dupe_refid = keeper.id, dupe.id, dupe.refid
            cert_id = CertificateService.create_certificate(
                descr='under the duplicate', caref=dupe_refid, dn={'CN': 'merge.example.test'},
                key_type='prime256v1', validity_days=30).id
            assert db.session.get(Certificate, cert_id).aki
            db.session.remove()

        met, errors, stats = _renewal_meets_the_repair(app, url, monkeypatch, cert_id, dupe_id)

        with app.app_context():
            row = db.session.get(Certificate, cert_id)
            moved_to, renewed = row.caref, row.serial_number
            records = CA.query.filter(CA.id.in_((keeper_id, dupe_id))).count()
            keeper_refid = db.session.get(CA, keeper_id).refid
            db.session.remove()
    assert met, errors
    assert errors == []
    assert stats and stats[0]['deduplicated'] == 1
    assert records == 1 and moved_to == keeper_refid and renewed


def _renewal_meets_the_repair(app, url, monkeypatch, cert_id, ca_id):
    """An in-place renewal of *cert_id* under *ca_id* paused holding its certificate row, then the
    SKI/AKI repair run until it waits on a lock, then the renewal let go and held after its
    commit until the repair is over (the merge lands before it reads on): (met, errors, stats)."""
    from services.cert import renewal
    from services.ski_aki_backfill import backfill_ski_aki
    holds, release, repaired = threading.Event(), threading.Event(), threading.Event()
    errors, pids, stats = [], {}, []
    reread, committed = renewal._reread, renewal.commit_or_rollback

    def pause_holding_the_row(*args):
        fresh = reread(*args)
        if threading.current_thread().name == 'in-place':
            holds.set()
            release.wait(30)
        return fresh
    monkeypatch.setattr(renewal, '_reread', pause_holding_the_row)

    def commit_then_wait_for_the_repair(*args, **kwargs):
        done = committed(*args, **kwargs)
        if threading.current_thread().name == 'in-place':
            repaired.wait(30)
        return done
    monkeypatch.setattr(renewal, 'commit_or_rollback', commit_then_wait_for_the_repair)

    def in_place():
        with app.app_context():
            engine, pids['in-place'] = _own_session(url)
            try:
                renewal.renew_certificate_in_place(db.session.get(Certificate, cert_id),
                                                   db.session.get(CA, ca_id))
            except Exception as exc:  # noqa: BLE001
                errors.append(('in-place', repr(exc)))
            finally:
                holds.set()
                db.session.remove()
                engine.dispose()

    def repair():
        with app.app_context():
            engine, pids['repair'] = _own_session(url)
            try:
                stats.append(backfill_ski_aki())
            except Exception as exc:  # noqa: BLE001
                errors.append(('repair', repr(exc)))
            finally:
                repaired.set()
                db.session.remove()
                engine.dispose()

    t_a = threading.Thread(target=in_place, name='in-place')
    t_a.start()
    assert holds.wait(30)
    t_b = threading.Thread(target=repair, name='repair')
    t_b.start()
    # The repair blocks on the certificate row the renewal holds, then the renewal goes on
    met = _waits_on_a_lock(url, _pid_of(pids, 'repair'))
    release.set()
    t_a.join(60)
    t_b.join(60)
    return met, errors, stats


def _intermediate(root_key, root_cert):
    from datetime import datetime, timedelta, timezone
    key = ec.generate_private_key(ec.SECP256R1())
    now = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder()
            .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f'Sub {uuid.uuid4().hex[:8]}')]))
            .issuer_name(root_cert.subject).public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=1825))
            .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(root_key.public_key()),
                           critical=False)
            .sign(root_key, hashes.SHA256()))
    return key, cert


def test_a_renewal_and_the_merge_of_a_rechained_orphan_record_do_not_deadlock(app, monkeypatch):
    """Two records of one intermediate, the lower-id one orphan: the repair re-chains it (phase 2,
    a write on the anchor both records lock), then merges the other into it (phase 4, which locks
    the other's certificates). A renewal under the other holds its certificate and waits for the
    anchor: the repair commits the re-chaining before it asks for certificates, so both finish."""
    from services.cert_service import CertificateService
    from tests.test_backup_cross_installation import _bound_to
    from tests.test_restore_reference_resolution_pg import _a_schema_of_our_own

    schema = f'renewal_rechain_{uuid.uuid4().hex[:6]}'
    with _a_schema_of_our_own(schema) as url, _bound_to(app, url, is_postgresql=True):
        with app.app_context():
            root_key, root_cert = _authority()
            root = _ca_row(root_key, root_cert)
            key, cert = _intermediate(root_key, root_cert)
            orphan = _ca_row(key, cert)
            linked = _ca_row(key, cert)
            for row, digest in ((root, root_cert), (orphan, cert), (linked, cert)):
                row.ski = digest.extensions.get_extension_for_class(
                    x509.SubjectKeyIdentifier).value.digest.hex(':').upper()
                row.cdp_enabled = False
                row.enforce_unique_subject = True
            orphan.caref, linked.caref = None, root.refid
            db.session.commit()
            orphan_id, linked_id, linked_refid = orphan.id, linked.id, linked.refid
            assert orphan_id < linked_id  # the orphan is the anchor of the twins
            issued = CertificateService.create_certificate(
                descr='under the linked record', caref=linked_refid,
                dn={'CN': 'rechain.example.test'}, key_type='prime256v1', validity_days=30)
            cert_id, first_serial = issued.id, issued.serial_number
            db.session.remove()

        met, errors, stats = _renewal_meets_the_repair(app, url, monkeypatch, cert_id, linked_id)

        with app.app_context():
            row = db.session.get(Certificate, cert_id)
            moved_to, renewed = row.caref, row.serial_number
            kept = db.session.get(CA, orphan_id)
            kept_refid, kept_parent = kept.refid, kept.caref
            gone = db.session.get(CA, linked_id) is None
            db.session.remove()
    assert met, errors
    assert errors == []
    assert stats and stats[0]['rechained_cas'] == 1 and stats[0]['deduplicated'] == 1
    assert gone and moved_to == kept_refid and kept_parent and renewed != first_serial


def _cross(key, cert):
    """A cross-certificate of *cert*'s subject and key, signed by another root."""
    from datetime import datetime, timedelta, timezone
    other_key, other = _authority()
    now = datetime.now(timezone.utc)
    crossed = (x509.CertificateBuilder()
               .subject_name(cert.subject).issuer_name(other.subject).public_key(key.public_key())
               .serial_number(x509.random_serial_number())
               .not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=1825))
               .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
               .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
               .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(other_key.public_key()),
                              critical=False)
               .sign(other_key, hashes.SHA256()))
    return other_key, other, crossed


def test_a_renewal_under_a_cross_record_and_the_merge_of_its_root_records_do_not_deadlock(
        app, monkeypatch):
    """One key, two certificates (a root and its cross-certificate), each stored twice: two merges
    in one pass. The first writes the lowest record, the anchor a renewal under the cross record
    waits for while it holds its certificate; the second asks for that certificate. Every
    certificate the pass moves is locked before its first CA write, so both finish."""
    from services.cert_service import CertificateService
    from tests.test_backup_cross_installation import _bound_to
    from tests.test_restore_reference_resolution_pg import _a_schema_of_our_own

    schema = f'renewal_cross_{uuid.uuid4().hex[:6]}'
    with _a_schema_of_our_own(schema) as url, _bound_to(app, url, is_postgresql=True):
        with app.app_context():
            key, cert = _authority()
            other_key, other, crossed = _cross(key, cert)
            root_a, root_b = _ca_row(key, cert), _ca_row(key, cert)
            cross_a, cross_b = _ca_row(key, crossed), _ca_row(key, crossed)
            issuer = _ca_row(other_key, other)
            ski = cert.extensions.get_extension_for_class(x509.SubjectKeyIdentifier).value.digest
            for row in (root_a, root_b, cross_a, cross_b, issuer):
                row.ski = (ski if row is not issuer else other.extensions.get_extension_for_class(
                    x509.SubjectKeyIdentifier).value.digest).hex(':').upper()
                row.cdp_enabled = False
                row.enforce_unique_subject = True
            cross_a.caref = cross_b.caref = issuer.refid
            db.session.commit()
            ids = root_a.id, root_b.id, cross_a.id, cross_b.id
            assert ids == tuple(sorted(ids))  # the first root record is the anchor of all four
            issued = CertificateService.create_certificate(
                descr='under the second cross record', caref=cross_b.refid,
                dn={'CN': 'cross-merge.example.test'}, key_type='prime256v1', validity_days=30)
            cert_id, first_serial = issued.id, issued.serial_number
            db.session.remove()

        met, errors, stats = _renewal_meets_the_repair(app, url, monkeypatch, cert_id, ids[3])

        with app.app_context():
            row = db.session.get(Certificate, cert_id)
            moved_to, renewed = row.caref, row.serial_number
            left = {c.id for c in CA.query.filter(CA.id.in_(ids)).all()}
            cross_refid = db.session.get(CA, ids[2]).refid
            db.session.remove()
    assert met, errors
    assert errors == []
    assert stats and stats[0]['deduplicated'] == 2
    assert left == {ids[0], ids[2]} and moved_to == cross_refid and renewed != first_serial


def test_a_renewal_and_the_identifier_fill_of_its_ca_do_not_deadlock(app, monkeypatch):
    """A CA and a certificate under it both lacking their key identifiers (phase 1): the CA row
    is written and committed before the certificate rows are asked for, so a renewal holding its
    certificate and waiting for the CA row is never waited on by a pass holding that row."""
    from services.cert_service import CertificateService
    from tests.test_backup_cross_installation import _bound_to
    from tests.test_restore_reference_resolution_pg import _a_schema_of_our_own

    schema = f'renewal_fill_{uuid.uuid4().hex[:6]}'
    with _a_schema_of_our_own(schema) as url, _bound_to(app, url, is_postgresql=True):
        with app.app_context():
            key, cert = _authority()
            ca = _ca_row(key, cert)
            ca.cdp_enabled, ca.enforce_unique_subject = False, True
            db.session.commit()
            issued = CertificateService.create_certificate(
                descr='identifiers to fill', caref=ca.refid, dn={'CN': 'fill.example.test'},
                key_type='prime256v1', validity_days=30)
            cert_id, ca_id, first_serial = issued.id, ca.id, issued.serial_number
            db.session.execute(text('UPDATE certificates SET aki = NULL, ski = NULL WHERE id = :i'),
                               {'i': cert_id})
            db.session.execute(text('UPDATE certificate_authorities SET ski = NULL WHERE id = :i'),
                               {'i': ca_id})
            db.session.commit()
            db.session.remove()

        met, errors, stats = _renewal_meets_the_repair(app, url, monkeypatch, cert_id, ca_id)

        with app.app_context():
            row = db.session.get(Certificate, cert_id)
            renewed, aki = row.serial_number, row.aki
            ski = db.session.get(CA, ca_id).ski
            db.session.remove()
    assert met, errors
    assert errors == []
    assert stats and stats[0]['updated_cas'] == 1 and stats[0]['updated_certs'] == 1
    assert renewed != first_serial and aki == ski
