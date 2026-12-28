"""In-place renewal produces what issuance would: the issuer's own
extensions rebuilt from the CA's configuration, a Key Usage the key type can
honour, a key at least as strong as issuance requires, the CT policy applied,
the real issuer resolved by signature, and never a certificate whose key the
device holds.
"""

import base64
import json
from datetime import datetime, timedelta, timezone

import pytest
from cryptography import x509
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.x509.oid import ExtensionOID, NameOID

from models import CA, Certificate, RevokedSerial, db
from services.cert.renewal import RenewalError, renew_certificate_in_place, resolve_issuing_ca
from utils.key_codec import load_pem_bytes, store_pem_bytes

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')

SCT_LIST_OID = x509.ObjectIdentifier('1.3.6.1.4.1.11129.2.4.2')


def _ca_material(app, ca_id):
    with app.app_context():
        ca = db.session.get(CA, ca_id)
        ca_cert = x509.load_pem_x509_certificate(base64.b64decode(ca.crt), default_backend())
        ca_key = serialization.load_pem_private_key(
            load_pem_bytes(ca.prv, context='test'), password=None, backend=default_backend())
        return ca.refid, ca_cert, ca_key


def _craft_row(app, ca_id, key, cn, *, key_usage=None, extra=(), caref='auto', with_key=True,
               source='manual', days=30, issued_days_ago=1):
    """A leaf signed by the CA row's key, stored the way older issuance did."""
    refid, ca_cert, ca_key = _ca_material(app, ca_id)
    now = datetime.now(timezone.utc)
    builder = (
        x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)]))
        .issuer_name(ca_cert.subject).public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=issued_days_ago)).not_valid_after(now + timedelta(days=days))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName(cn)]), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
    )
    if key_usage is not None:
        builder = builder.add_extension(key_usage, critical=True)
    for ext, critical in extra:
        builder = builder.add_extension(ext, critical)
    cert = builder.sign(ca_key, hashes.SHA256())
    with app.app_context():
        row = Certificate(
            refid=f'renew-{cn}'[:36], descr=cn,
            caref=(refid if caref == 'auto' else caref),
            crt=base64.b64encode(cert.public_bytes(serialization.Encoding.PEM)).decode(),
            prv=store_pem_bytes(key.private_bytes(
                serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption())) if with_key else None,
            cert_type='server_cert', subject=cert.subject.rfc4514_string(),
            issuer=cert.issuer.rfc4514_string(), serial_number=str(cert.serial_number),
            valid_from=(now - timedelta(days=issued_days_ago)).replace(tzinfo=None),
            valid_to=(now + timedelta(days=days)).replace(tzinfo=None),
            source=source, created_by='admin',
        )
        db.session.add(row)
        db.session.commit()
        return row.id


def _renew(app, row_id, **kwargs):
    with app.app_context():
        row = db.session.get(Certificate, row_id)
        result = renew_certificate_in_place(row, username='admin', **kwargs)
        db.session.commit()
        row = db.session.get(Certificate, row_id)
        return result, x509.load_pem_x509_certificate(base64.b64decode(row.crt), default_backend())


def _drop(app, *row_ids):
    with app.app_context():
        for rid in row_ids:
            row = db.session.get(Certificate, rid)
            if row:
                RevokedSerial.query.filter_by(certificate_id=rid).delete()
                db.session.delete(row)
        db.session.commit()


def _ku(**flags):
    base = dict(digital_signature=False, key_encipherment=False, content_commitment=False,
                data_encipherment=False, key_agreement=False, key_cert_sign=False,
                crl_sign=False, encipher_only=False, decipher_only=False)
    base.update(flags)
    return x509.KeyUsage(**base)


class TestRenewalMatchesIssuance:

    def test_ec_key_loses_key_encipherment_on_renewal(self, app, create_ca):
        ca = create_ca(cn='Renewal KU CA')
        key = ec.generate_private_key(ec.SECP256R1())
        rid = _craft_row(app, ca['id'], key, 'ku.example.test',
                         key_usage=_ku(digital_signature=True, key_encipherment=True))
        try:
            _, renewed = _renew(app, rid, rekey=True)
            ku = renewed.extensions.get_extension_for_oid(ExtensionOID.KEY_USAGE).value
            assert ku.digital_signature and not ku.key_encipherment
        finally:
            _drop(app, rid)

    def test_pointer_extensions_follow_the_ca_configuration(self, app, create_ca):
        ca = create_ca(cn='Renewal CDP CA')
        stale = x509.CRLDistributionPoints([x509.DistributionPoint(
            full_name=[x509.UniformResourceIdentifier('http://old.example.test/ca.crl')],
            relative_name=None, reasons=None, crl_issuer=None)])
        # a syntactically valid, empty SCT list (OCTET STRING of a 0-length TLS list)
        sct = x509.UnrecognizedExtension(SCT_LIST_OID, b'\x04\x02\x00\x00')
        rid = _craft_row(app, ca['id'], rsa.generate_private_key(65537, 2048), 'cdp.example.test',
                         key_usage=_ku(digital_signature=True, key_encipherment=True),
                         extra=[(stale, False), (sct, False)])
        with app.app_context():
            row = db.session.get(CA, ca['id'])
            row.cdp_enabled = True
            row.set_cdp_urls(['http://ca.example.test/{ca_refid}.crl'])
            db.session.commit()
            expected = 'http://ca.example.test/' + row.url_ref + '.crl'
        try:
            _, renewed = _renew(app, rid)
            cdp = renewed.extensions.get_extension_for_oid(ExtensionOID.CRL_DISTRIBUTION_POINTS).value
            assert [n.value for dp in cdp for n in dp.full_name] == [expected]
            with pytest.raises(x509.ExtensionNotFound):
                renewed.extensions.get_extension_for_oid(SCT_LIST_OID)
            assert renewed.not_valid_before_utc < datetime.now(timezone.utc)
        finally:
            _drop(app, rid)

    def test_weak_key_is_refused(self, app, create_ca):
        ca = create_ca(cn='Renewal weak key CA')
        rid = _craft_row(app, ca['id'], rsa.generate_private_key(65537, 1024), 'weak.example.test',
                         key_usage=_ku(digital_signature=True, key_encipherment=True))
        try:
            with pytest.raises(RenewalError):
                _renew(app, rid, rekey=False)
            with pytest.raises(RenewalError):
                _renew(app, rid, rekey=True)
        finally:
            _drop(app, rid)

    def test_ct_policy_applies(self, app, create_ca, monkeypatch):
        ca = create_ca(cn='Renewal CT CA')
        rid = _craft_row(app, ca['id'], rsa.generate_private_key(65537, 2048), 'ct.example.test',
                         key_usage=_ku(digital_signature=True, key_encipherment=True))
        import utils.ct_client as ct_client

        def refuse(cert, issuer_cert, issuer_key):
            raise ValueError('ct_required: no SCT could be obtained')
        monkeypatch.setattr(ct_client, 'apply_ct_policy', refuse)
        try:
            with pytest.raises(RenewalError, match='SCT'):
                _renew(app, rid)
        finally:
            _drop(app, rid)


class TestIssuerResolution:

    def test_signature_decides_between_homonymous_cas(self, app, create_ca):
        first = create_ca(cn='Homonym CA')
        second = create_ca(cn='Homonym CA')
        with app.app_context():
            a, b = db.session.get(CA, first['id']), db.session.get(CA, second['id'])
            assert a.subject == b.subject
        rid = _craft_row(app, second['id'], rsa.generate_private_key(65537, 2048), 'homonym.example.test',
                         key_usage=_ku(digital_signature=True, key_encipherment=True), caref=None)
        try:
            with app.app_context():
                row = db.session.get(Certificate, rid)
                assert resolve_issuing_ca(row).id == second['id']
            result, _ = _renew(app, rid)
            with app.app_context():
                row = db.session.get(Certificate, rid)
                assert row.caref == db.session.get(CA, second['id']).refid
                # The certificate it replaced learned its CA too, so its revocation reaches that CRL
                assert [v.caref for v in Certificate.query.filter_by(version_of_id=rid)] == [row.caref]
        finally:
            _drop(app, rid)

    def test_a_certificate_no_ca_signed_is_not_renewed_by_a_namesake(self, app, create_ca):
        create_ca(cn='Namesake CA')
        foreign_key = rsa.generate_private_key(65537, 2048)
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'Namesake CA')])
        now = datetime.now(timezone.utc)
        leaf = (x509.CertificateBuilder().subject_name(
            x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'foreign.example.test')]))
            .issuer_name(name).public_key(foreign_key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=30))
            .sign(foreign_key, hashes.SHA256()))
        with app.app_context():
            row = Certificate(refid='renew-foreign', descr='foreign', caref=None,
                              crt=base64.b64encode(leaf.public_bytes(serialization.Encoding.PEM)).decode(),
                              cert_type='server_cert', subject=leaf.subject.rfc4514_string(),
                              issuer=leaf.issuer.rfc4514_string(), serial_number=str(leaf.serial_number),
                              valid_from=(now - timedelta(days=1)).replace(tzinfo=None),
                              valid_to=(now + timedelta(days=30)).replace(tzinfo=None), source='manual')
            db.session.add(row)
            db.session.commit()
            rid = row.id
        try:
            with app.app_context():
                assert resolve_issuing_ca(db.session.get(Certificate, rid)) is None
        finally:
            _drop(app, rid)


class TestDeviceHeldKeys:

    def test_manual_renewal_refuses_a_certificate_without_its_key(self, app, create_ca):
        ca = create_ca(cn='Renewal device key CA')
        rid = _craft_row(app, ca['id'], rsa.generate_private_key(65537, 2048), 'scep-device.example.test',
                         key_usage=_ku(digital_signature=True, key_encipherment=True),
                         with_key=False, source='scep')
        try:
            with pytest.raises(RenewalError) as exc:
                _renew(app, rid, rekey=True)
            assert exc.value.status == 409
            with app.app_context():
                row = db.session.get(Certificate, rid)
                assert row.prv is None
                assert RevokedSerial.query.filter_by(certificate_id=rid).count() == 0
        finally:
            _drop(app, rid)

    def test_scheduler_never_selects_a_certificate_without_its_key(self, app, create_ca):
        from services.auto_renewal_service import AutoRenewalService
        ca = create_ca(cn='Renewal scheduler CA')
        rid = _craft_row(app, ca['id'], rsa.generate_private_key(65537, 2048), 'est-device.example.test',
                         key_usage=_ku(digital_signature=True, key_encipherment=True),
                         with_key=False, source='est', days=5)
        try:
            with app.app_context():
                config = AutoRenewalService.get_renewal_config()
                previous = dict(config)
                AutoRenewalService.set_renewal_config({**config, 'enabled': True, 'days_before_expiry': 30,
                                                       'renewal_sources': ['scep', 'acme', 'est']})
                try:
                    selected = [c.id for c in AutoRenewalService.get_certificates_for_renewal()]
                    assert rid not in selected
                finally:
                    AutoRenewalService.set_renewal_config(previous)
        finally:
            _drop(app, rid)

    def test_scheduler_selects_a_certificate_whose_key_it_holds(self, app, create_ca):
        from services.auto_renewal_service import AutoRenewalService
        ca = create_ca(cn='Renewal scheduler keyed CA')
        rid = _craft_row(app, ca['id'], rsa.generate_private_key(65537, 2048), 'keyed.example.test',
                         key_usage=_ku(digital_signature=True, key_encipherment=True),
                         with_key=True, source='manual', days=5, issued_days_ago=360)
        try:
            with app.app_context():
                previous = dict(AutoRenewalService.get_renewal_config())
                AutoRenewalService.set_renewal_config({**previous, 'enabled': True, 'days_before_expiry': 30,
                                                       'renewal_sources': ['manual']})
                try:
                    config = AutoRenewalService.get_renewal_config()
                    assert config['renewal_sources'] == ['manual'] and config['days_before_expiry'] == 30
                    assert rid in [c.id for c in AutoRenewalService.get_certificates_for_renewal()]
                finally:
                    AutoRenewalService.set_renewal_config(previous)
        finally:
            _drop(app, rid)


    @pytest.mark.parametrize('issued_days_ago, days_left, selected', [
        (1, 26, False),    # 27-day certificate on its first day: not yet
        (19, 8, True),     # same lifetime, last third reached
        (15 / 1440, 30, False),  # 30 days plus the 15-minute notBefore skew
        (1, 30, False),    # 31-day certificate on its first day
        (60, 20, True),    # 80 days long, inside both the window and its last third
        (40, 35, False),   # outside the 30-day window
        (300, 29, True),   # a year long: the 30-day window applies as before
    ])
    def test_short_lived_certificate_waits_for_its_last_third(self, app, create_ca,
                                                              issued_days_ago, days_left, selected):
        from services.auto_renewal_service import AutoRenewalService
        ca = create_ca(cn='Renewal window CA')
        rid = _craft_row(app, ca['id'], rsa.generate_private_key(65537, 2048),
                         f'window-{round(issued_days_ago, 3)}-{days_left}.example.test',
                         key_usage=_ku(digital_signature=True, key_encipherment=True),
                         source='manual', days=days_left, issued_days_ago=issued_days_ago)
        try:
            with app.app_context():
                previous = dict(AutoRenewalService.get_renewal_config())
                AutoRenewalService.set_renewal_config({**previous, 'enabled': True, 'days_before_expiry': 30,
                                                       'renewal_sources': ['manual']})
                try:
                    found = rid in [c.id for c in AutoRenewalService.get_certificates_for_renewal()]
                    assert found is selected
                finally:
                    AutoRenewalService.set_renewal_config(previous)
        finally:
            _drop(app, rid)

    def test_renewed_short_lived_certificate_is_not_picked_again(self, app, create_ca):
        """A pass renews it; the next pass must leave the fresh 27 days alone."""
        from services.auto_renewal_service import AutoRenewalService
        ca = create_ca(cn='Renewal loop CA')
        rid = _craft_row(app, ca['id'], rsa.generate_private_key(65537, 2048), 'loop.example.test',
                         key_usage=_ku(digital_signature=True, key_encipherment=True),
                         source='manual', days=3, issued_days_ago=24)
        try:
            with app.app_context():
                previous = dict(AutoRenewalService.get_renewal_config())
                AutoRenewalService.set_renewal_config({**previous, 'enabled': True, 'days_before_expiry': 30,
                                                       'renewal_sources': ['manual']})
                try:
                    assert rid in [c.id for c in AutoRenewalService.get_certificates_for_renewal()]
                    _renew(app, rid)
                    assert rid not in [c.id for c in AutoRenewalService.get_certificates_for_renewal()]
                finally:
                    AutoRenewalService.set_renewal_config(previous)
        finally:
            _drop(app, rid)


class TestConcurrentRenewal:

    def test_second_renewal_of_a_stale_row_is_refused(self, app, create_ca):
        """The caller holds a row another worker renewed meanwhile: the
        serial it knows is the reference, the re-read only checks it."""
        ca = create_ca(cn='Renewal stale row CA')
        rid = _craft_row(app, ca['id'], rsa.generate_private_key(65537, 2048), 'stale-row.example.test',
                         key_usage=_ku(digital_signature=True, key_encipherment=True),
                         with_key=True, source='manual', days=5)
        try:
            with app.app_context():
                row = db.session.get(Certificate, rid)
                stale_serial = row.serial_number
                db.session.query(Certificate).filter(Certificate.id == rid).update(
                    {Certificate.serial_number: 'deadbeef'}, synchronize_session=False)
                db.session.commit()
                row = db.session.get(Certificate, rid)
                from sqlalchemy.orm.attributes import set_committed_value
                set_committed_value(row, 'serial_number', stale_serial)
                with pytest.raises(RenewalError) as exc:
                    renew_certificate_in_place(row, username='admin')
                assert exc.value.status == 409
                db.session.rollback()
                assert db.session.get(Certificate, rid).serial_number == 'deadbeef'
        finally:
            _drop(app, rid)

    def test_renewal_of_a_deleted_row_is_refused_cleanly(self, app, create_ca):
        ca = create_ca(cn='Renewal deleted row CA')
        rid = _craft_row(app, ca['id'], rsa.generate_private_key(65537, 2048), 'deleted-row.example.test',
                         key_usage=_ku(digital_signature=True, key_encipherment=True),
                         with_key=True, source='manual', days=5)
        with app.app_context():
            row = db.session.get(Certificate, rid)
            db.session.query(Certificate).filter(Certificate.id == rid).delete(synchronize_session=False)
            db.session.commit()
            with pytest.raises(RenewalError) as exc:
                renew_certificate_in_place(row, username='admin')
            assert exc.value.status == 404
            db.session.rollback()

    def test_renewal_after_the_reread_race_is_refused(self, app, create_ca, monkeypatch):
        ca = create_ca(cn='Renewal race CA')
        rid = _craft_row(app, ca['id'], rsa.generate_private_key(65537, 2048), 'race.example.test',
                         key_usage=_ku(digital_signature=True, key_encipherment=True))
        try:
            with app.app_context():
                row = db.session.get(Certificate, rid)
                # The renewal re-reads the row first (locked on PostgreSQL;
                # SQLite takes no row lock): another worker renews it right
                # after that read, so the serial this worker holds is stale
                # by the time it writes
                import services.cert.renewal as renewal_module
                original_resolve = renewal_module.resolve_issuing_ca

                def resolve_after_concurrent_renewal(cert):
                    db.session.query(Certificate).filter(Certificate.id == rid).update(
                        {Certificate.serial_number: 'deadbeef'}, synchronize_session=False)
                    return original_resolve(cert)
                monkeypatch.setattr(renewal_module, 'resolve_issuing_ca', resolve_after_concurrent_renewal)
                with pytest.raises(RenewalError) as exc:
                    renew_certificate_in_place(row, username='admin')
                assert exc.value.status == 409
                db.session.rollback()
        finally:
            _drop(app, rid)


class TestWaitingCertificates:
    """#387: a pass that renews nothing says what it left alone and why."""

    CONFIG = {'enabled': True, 'days_before_expiry': 14, 'renewal_sources': ['manual']}

    def _waiting(self, app):
        from services.auto_renewal_service import AutoRenewalService
        with app.app_context():
            return AutoRenewalService.waiting_certificates(self.CONFIG)

    def test_each_reason_is_counted(self, app, create_ca):
        ca = create_ca(cn='Renewal waiting CA')
        key = rsa.generate_private_key(65537, 2048)
        ku = _ku(digital_signature=True, key_encipherment=True)
        before = self._waiting(app)
        rows = [
            # A 7-day certificate with 6 days left: due only in its last third
            _craft_row(app, ca['id'], key, 'wait-early.example.test', key_usage=ku, days=6),
            _craft_row(app, ca['id'], key, 'wait-nokey.example.test', key_usage=ku, with_key=False, days=5),
            _craft_row(app, ca['id'], key, 'wait-acme.example.test', key_usage=ku, source='acme',
                       days=5, issued_days_ago=300),
            # Due, so renewed rather than waiting
            _craft_row(app, ca['id'], key, 'wait-due.example.test', key_usage=ku, days=5,
                       issued_days_ago=300),
            # Outside the window altogether
            _craft_row(app, ca['id'], key, 'wait-far.example.test', key_usage=ku, days=40,
                       with_key=False),
        ]
        try:
            after = self._waiting(app)
            assert {k: after[k] - before[k] for k in after} == {
                'not_yet_due': 1, 'no_private_key': 1, 'source_excluded': 1, 'too_short': 0,
            }
        finally:
            _drop(app, *rows)

    def test_a_null_source_is_a_manual_one(self, app, create_ca):
        """A NULL source reads as manual, as the API shows it: picked and not counted as excluded,
        unless manual itself is excluded."""
        from services.auto_renewal_service import AutoRenewalService
        ca = create_ca(cn='Renewal null source CA')
        rid = _craft_row(app, ca['id'], rsa.generate_private_key(65537, 2048), 'wait-null.example.test',
                         key_usage=_ku(digital_signature=True, key_encipherment=True),
                         days=5, issued_days_ago=300)
        try:
            with app.app_context():
                # The model fills a None source with its default at insert: write the NULL after
                Certificate.query.filter_by(id=rid).update({'source': None}, synchronize_session=False)
                db.session.commit()
                assert db.session.get(Certificate, rid).source is None
                previous = dict(AutoRenewalService.get_renewal_config())
                try:
                    for sources, picked in ((['manual'], True), (['acme'], False)):
                        Certificate.query.filter_by(id=rid).update({'revoked': True}, synchronize_session=False)
                        before = AutoRenewalService.waiting_certificates({**previous, 'days_before_expiry': 14,
                                                                          'renewal_sources': sources})
                        Certificate.query.filter_by(id=rid).update({'revoked': False}, synchronize_session=False)
                        db.session.commit()
                        config = {**previous, 'enabled': True, 'days_before_expiry': 14,
                                  'renewal_sources': sources}
                        AutoRenewalService.set_renewal_config(config)
                        assert (rid in [c.id for c in AutoRenewalService.get_certificates_for_renewal()]) is picked
                        waiting = AutoRenewalService.waiting_certificates(config)
                        assert waiting['source_excluded'] - before['source_excluded'] == (0 if picked else 1)
                finally:
                    AutoRenewalService.set_renewal_config(previous)
        finally:
            _drop(app, rid)

    def test_a_lifetime_under_three_passes_is_left_to_its_protocol(self, app, create_ca, monkeypatch):
        """#477: the pass runs every 12 hours, so only a lifetime of 36 hours or more is sure
        to meet one in its last third; a shorter certificate is never renewed by it, and said so."""
        from services.auto_renewal_service import AutoRenewalService, MIN_RENEWABLE_LIFETIME
        assert MIN_RENEWABLE_LIFETIME == timedelta(hours=36)
        ca = create_ca(cn='Renewal too short CA')
        key = rsa.generate_private_key(65537, 2048)
        ku = _ku(digital_signature=True, key_encipherment=True)
        before = self._waiting(app)
        # Both in their last third: 10 minutes left of an hour, 6 hours left of 36 h and 35 h
        hour = _craft_row(app, ca['id'], key, 'short-hour.example.test', key_usage=ku,
                          days=10 / 1440, issued_days_ago=50 / 1440)
        under = _craft_row(app, ca['id'], key, 'short-35h.example.test', key_usage=ku,
                           days=6 / 24, issued_days_ago=29 / 24)
        enough = _craft_row(app, ca['id'], key, 'short-36h.example.test', key_usage=ku,
                            days=6 / 24, issued_days_ago=30 / 24)
        try:
            after = self._waiting(app)
            assert after['too_short'] - before['too_short'] == 2
            assert after['not_yet_due'] == before['not_yet_due']
            monkeypatch.setattr(AutoRenewalService, 'get_renewal_config', staticmethod(lambda: dict(self.CONFIG)))
            with app.app_context():
                due = {c.id for c in AutoRenewalService.get_certificates_for_renewal()}
            assert enough in due and hour not in due and under not in due
        finally:
            _drop(app, hour, under, enough)

    def test_the_settings_say_the_shortest_lifetime_renewed(self, auth_client):
        data = auth_client.get('/api/v2/settings/auto-renewal').get_json()['data']
        assert data['min_lifetime_seconds'] == 36 * 3600

    def test_the_run_reports_them(self, app, monkeypatch):
        from services.auto_renewal_service import AutoRenewalService
        monkeypatch.setattr(AutoRenewalService, 'get_renewal_config', staticmethod(lambda: dict(self.CONFIG)))
        monkeypatch.setattr(AutoRenewalService, 'get_certificates_for_renewal', staticmethod(lambda: []))
        waiting = {'not_yet_due': 2, 'no_private_key': 0, 'source_excluded': 1}
        monkeypatch.setattr(AutoRenewalService, 'waiting_certificates', staticmethod(lambda config: waiting))
        with app.app_context():
            assert AutoRenewalService.run_auto_renewal()['waiting'] == waiting

    def test_a_certificate_the_run_renews_is_not_counted_as_waiting(self, app, create_ca, monkeypatch):
        from services.auto_renewal_service import AutoRenewalService
        ca = create_ca(cn='Renewal waiting run CA')
        # A 7-day certificate with 1 day left: due now, and once renewed its
        # 7 fresh days still fall inside the 14-day window
        rid = _craft_row(app, ca['id'], rsa.generate_private_key(65537, 2048), 'wait-run.example.test',
                         key_usage=_ku(digital_signature=True, key_encipherment=True),
                         days=1, issued_days_ago=6)
        monkeypatch.setattr(AutoRenewalService, 'get_renewal_config', staticmethod(lambda: dict(self.CONFIG)))
        try:
            with app.app_context():
                before = AutoRenewalService.waiting_certificates(self.CONFIG)
                due = [c for c in AutoRenewalService.get_certificates_for_renewal() if c.id == rid]
                assert due
                monkeypatch.setattr(AutoRenewalService, 'get_certificates_for_renewal', staticmethod(lambda: due))
                stats = AutoRenewalService.run_auto_renewal()
                assert stats['renewed'] == 1, stats
                assert stats['waiting'] == before
        finally:
            _drop(app, rid)
