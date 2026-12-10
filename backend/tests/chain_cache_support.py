"""CA hierarchies written straight to the database, for the query counts of the chain walks."""
import base64
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

MARK = 'chain-cache-scope'


def _cert(cn, key, issuer=None, issuer_key=None):
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])
    now = datetime.now(timezone.utc)
    builder = (x509.CertificateBuilder().subject_name(name)
               .issuer_name(issuer.subject if issuer is not None else name)
               .public_key(key.public_key()).serial_number(x509.random_serial_number())
               .not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=365))
               .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
               .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
               .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(
                   (issuer_key or key).public_key()), critical=False))
    return builder.sign(issuer_key or key, hashes.SHA256())


def _row(cert, caref=None):
    from models import CA
    return CA(refid=str(uuid.uuid4()), descr=MARK, caref=caref,
              crt=base64.b64encode(cert.public_bytes(serialization.Encoding.PEM)).decode(),
              subject=cert.subject.rfc4514_string(), issuer=cert.issuer.rfc4514_string(),
              serial_number=format(cert.serial_number, 'X'),
              ski=cert.extensions.get_extension_for_class(
                  x509.SubjectKeyIdentifier).value.key_identifier.hex(':').upper(),
              valid_from=cert.not_valid_before_utc.replace(tzinfo=None),
              valid_to=cert.not_valid_after_utc.replace(tzinfo=None), cdp_enabled=True, imported_from='manual')


def make_cas(n):
    """A key-less root serving an uploaded CRL that holds its first subordinate, and *n* - 1
    subordinates under it. Call inside an app context; returns the root's refid."""
    from models import db
    from models.crl import CRLMetadata
    root_key = ec.generate_private_key(ec.SECP256R1())
    root_cert = _cert(f'{MARK} root {uuid.uuid4().hex[:6]}', root_key)
    root = _row(root_cert)
    db.session.add(root)
    db.session.flush()
    subs = []
    for i in range(n - 1):
        cert = _cert(f'{MARK} sub {i} {uuid.uuid4().hex[:6]}', ec.generate_private_key(ec.SECP256R1()),
                     root_cert, root_key)
        subs.append(cert)
        db.session.add(_row(cert, root.refid))
    now = datetime.now(timezone.utc)
    builder = (x509.CertificateRevocationListBuilder().issuer_name(root_cert.subject)
               .last_update(now).next_update(now + timedelta(days=7))
               .add_extension(x509.CRLNumber(1), critical=False))
    if subs:
        builder = builder.add_revoked_certificate(
            x509.RevokedCertificateBuilder().serial_number(subs[0].serial_number).revocation_date(now)
            .add_extension(x509.CRLReason(x509.ReasonFlags.certificate_hold), critical=False).build())
    crl = builder.sign(root_key, hashes.SHA256())
    db.session.add(CRLMetadata(
        ca_id=root.id, crl_number=1, this_update=now.replace(tzinfo=None),
        next_update=(now + timedelta(days=7)).replace(tzinfo=None), is_external=True,
        crl_pem=crl.public_bytes(serialization.Encoding.PEM).decode(),
        crl_der=crl.public_bytes(serialization.Encoding.DER), revoked_count=1 if subs else 0))
    db.session.commit()
    return root.refid


def make_same_key_pairs(k):
    """*k* roots stored twice under the same subject and key, both records publishing a CRL (the
    records a renewal keeping its key leaves). Call inside an app context."""
    from models import db
    for _ in range(k):
        key = ec.generate_private_key(ec.SECP256R1())
        cn = f'{MARK} twin {uuid.uuid4().hex[:6]}'
        db.session.add_all([_row(_cert(cn, key)), _row(_cert(cn, key))])
    db.session.commit()


def drop_cas():
    """Remove what make_cas wrote. Call inside an app context."""
    from models import CA, db
    from models.crl import CRLMetadata
    ids = [ca.id for ca in CA.query.filter_by(descr=MARK)]
    if ids:
        CRLMetadata.query.filter(CRLMetadata.ca_id.in_(ids)).delete(synchronize_session=False)
        CA.query.filter(CA.caref.isnot(None), CA.id.in_(ids)).delete(synchronize_session=False)
        CA.query.filter(CA.id.in_(ids)).delete(synchronize_session=False)
    db.session.commit()


@contextmanager
def cas_in_database(app, n, same_key_pairs=0):
    with app.app_context():
        make_cas(n)
        make_same_key_pairs(same_key_pairs)
    try:
        yield
    finally:
        with app.app_context():
            drop_cas()
