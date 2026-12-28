"""An intermediate CA whose key carries several certificates: two held roots, one that is not, a leaf.

I1 is certified by R1 (the certificate it holds), by R2 (held here) and by an outside root;
``renewed`` is a later certificate of the same key by R1, not installed yet."""
import base64
import uuid
from dataclasses import dataclass, field

from cryptography.hazmat.primitives import serialization

from models import CA, Certificate, db
from tests.fixtures.cross_pki import key_pem, make_cert, new_key, pem
from tests.test_serial_encoding_crl_ocsp import _make_ca
from utils.datetime_utils import utc_now


def b64(cert):
    return base64.b64encode(pem(cert).encode()).decode()


@dataclass
class KeyWorld:
    tag: str
    r1: int
    r2: int
    ca: int
    key: object
    current: object
    renewed: object
    by_r2: object
    by_ext: object
    leaf: object
    leaf_id: int
    roots: dict = field(default_factory=dict)
    ids: dict = field(default_factory=dict)

    @property
    def cn(self):
        return f'KW Int {self.tag}'

    def sign(self, root, **kwargs):
        """Another certificate of I1's key by *root* ('r1', 'r2')."""
        name, key = self.roots[root]
        return make_cert(self.cn, self.key, name, key, **kwargs)


def store_ca(cert, key=None, **columns):
    row = CA(refid=uuid.uuid4().hex, descr=columns.pop('descr', cert.subject.rfc4514_string()), serial=0, crt=b64(cert),
             prv=base64.b64encode(key_pem(key).encode()).decode() if key is not None else None,
             subject=cert.subject.rfc4514_string(), issuer=cert.issuer.rfc4514_string(),
             serial_number=str(cert.serial_number), ski=_ski(cert),
             valid_from=cert.not_valid_before_utc.replace(tzinfo=None),
             valid_to=cert.not_valid_after_utc.replace(tzinfo=None), **columns)
    db.session.add(row)
    db.session.commit()
    return row


def _ski(cert):
    from cryptography import x509
    return cert.extensions.get_extension_for_class(x509.SubjectKeyIdentifier).value.key_identifier.hex(':').upper()


def build_key_world(app, served=False, crosses=True):
    """The rows, crosses attached by the service (``ids['r2']``, ``ids['ext']``)."""
    from datetime import datetime, timedelta, timezone
    from services.ca import cross_certs
    tag = uuid.uuid4().hex[:8]
    key, ext_key, leaf_key = new_key(), new_key(), new_key()
    with app.app_context():
        r1, k1, _ = _make_ca(f'kw-r1-{tag}', f'KW R1 {tag}')
        r2, k2, _ = _make_ca(f'kw-r2-{tag}', f'KW R2 {tag}')
        for row in (r1, r2):
            row.ski = None
        cn, now = f'KW Int {tag}', datetime.now(timezone.utc)
        current = make_cert(cn, key, f'KW R1 {tag}', k1, days=100, not_before=now - timedelta(days=30))
        renewed = make_cert(cn, key, f'KW R1 {tag}', k1, days=300, not_before=now - timedelta(days=1))
        by_r2 = make_cert(cn, key, f'KW R2 {tag}', k2, days=200)
        by_ext = make_cert(cn, key, f'KW Outside {tag}', ext_key, days=200)
        ca = store_ca(current, key, caref=r1.refid, cdp_enabled=True, ocsp_enabled=True, descr=cn)
        leaf = make_cert(f'kw-{tag}.example', leaf_key, cn, key, ca=False, days=60, san=f'kw-{tag}.example')
        row = Certificate(refid=uuid.uuid4().hex, descr=f'kw leaf {tag}', caref=ca.refid, source='imported',
                          crt=b64(leaf), serial_number=str(leaf.serial_number),
                          prv=base64.b64encode(key_pem(leaf_key).encode()).decode(),
                          subject=leaf.subject.rfc4514_string(), issuer=leaf.issuer.rfc4514_string(),
                          valid_from=utc_now(), valid_to=leaf.not_valid_after_utc.replace(tzinfo=None))
        db.session.add(row)
        db.session.commit()
        ids = {}
        if crosses:
            ids['r2'] = cross_certs.attach_certificate(ca, by_r2, 'test', served=served)[0].id
            ids['ext'] = cross_certs.attach_certificate(ca, by_ext, 'test')[0].id
        return KeyWorld(tag, r1.id, r2.id, ca.id, key, current, renewed, by_r2, by_ext, leaf, row.id,
                        {'r1': (f'KW R1 {tag}', k1), 'r2': (f'KW R2 {tag}', k2)}, ids)


def fingerprint(cert):
    import hashlib
    return hashlib.sha256(cert.public_bytes(serialization.Encoding.DER)).hexdigest()


def ocsp_status(issuer_id, cert):
    from services.ocsp_service import OCSPService
    db.session.expire_all()
    return OCSPService().generate_response(db.session.get(CA, issuer_id), cert.serial_number)[1]


def crl_entries(issuer_id):
    """``{serial: entry}`` of the CRL *issuer_id* signs now."""
    from cryptography import x509
    from services.crl_service import CRLService
    crl = x509.load_pem_x509_crl(CRLService.generate_crl(issuer_id, username='test').crl_pem.encode())
    return {entry.serial_number: entry for entry in crl}


def served_crl_serials(issuer_id):
    """The serials of the CRL *issuer_id* serves, without signing another; empty when it serves none."""
    from cryptography import x509
    from services.crl_service import CRLService
    row = CRLService.get_latest_crl(issuer_id)
    return {entry.serial_number for entry in x509.load_pem_x509_crl(row.crl_pem.encode())} if row else set()
