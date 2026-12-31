"""A public-style PKI made outside UCM (root, intermediate, leaf) and the rows that hold parts of it."""
import base64
import uuid
from datetime import datetime, timedelta, timezone

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from models import CA, Certificate, User, db
from models.auth_certificate import AuthCertificate
from models.truststore import TrustedCertificate
from security.encryption import encrypt_private_key

PASSWORD = 'Passw0rd!2026'


def new_key():
    return ec.generate_private_key(ec.SECP256R1())


def sign(cn, key, issuer=None, issuer_key=None, ca=False, days=30):
    """*key*'s certificate, signed by *issuer* (a certificate) or by itself."""
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])
    now = datetime.now(timezone.utc)
    signer = issuer_key or key
    builder = (x509.CertificateBuilder().subject_name(name).issuer_name(issuer.subject if issuer else name)
               .public_key(key.public_key()).serial_number(x509.random_serial_number())
               .not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=days))
               .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True)
               .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
               .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(signer.public_key()), critical=False))
    if ca:
        builder = builder.add_extension(x509.KeyUsage(
            digital_signature=False, content_commitment=False, key_encipherment=False, data_encipherment=False,
            key_agreement=False, key_cert_sign=True, crl_sign=True, encipher_only=False, decipher_only=False),
            critical=True)
    else:
        builder = builder.add_extension(x509.SubjectAlternativeName([x509.DNSName(cn)]), critical=False)
    return builder.sign(signer, hashes.SHA256())


def pem(cert):
    return cert.public_bytes(serialization.Encoding.PEM).decode()


def key_pem(key):
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption()).decode()


def sha256(cert):
    return cert.fingerprint(hashes.SHA256()).hex()


def dn(cert):
    return cert.subject.rfc4514_string()


class Pki:
    """root signs inter signs leaf; no row of UCM until one is added."""

    def __init__(self, label=None):
        self.tag = label or uuid.uuid4().hex[:8]
        self.cert_ids = []
        self.root_key, self.inter_key, self.leaf_key = new_key(), new_key(), new_key()
        self.root = sign(f'Root {self.tag}', self.root_key, ca=True)
        self.inter = sign(f'Issuing {self.tag}', self.inter_key, self.root, self.root_key, ca=True)
        self.leaf = sign(f'www-{self.tag}.example.com', self.leaf_key, self.inter, self.inter_key)

    def hold(self, cert, key=None, parent=None):
        """A CA row holding *cert*; returns its refid."""
        ski = cert.extensions.get_extension_for_class(x509.SubjectKeyIdentifier).value.digest
        row = CA(refid=str(uuid.uuid4()), descr=cert.subject.rfc4514_string()[3:], subject=dn(cert),
                 issuer=cert.issuer.rfc4514_string(), ski=ski.hex(':').upper(), serial=0, caref=parent,
                 serial_number=str(cert.serial_number), valid_from=cert.not_valid_before_utc.replace(tzinfo=None),
                 valid_to=cert.not_valid_after_utc.replace(tzinfo=None),
                 crt=base64.b64encode(pem(cert).encode()).decode(), prv=_stored(key) if key else None)
        db.session.add(row)
        db.session.commit()
        return row.refid

    def trust(self, cert):
        row = TrustedCertificate(name=dn(cert)[3:], certificate_pem=pem(cert), fingerprint_sha256=sha256(cert),
                                 subject=dn(cert), issuer=cert.issuer.rfc4514_string(), purpose='root_ca')
        db.session.add(row)
        db.session.commit()
        return row.id

    def store_leaf(self, caref=None, inline=()):
        """The leaf and its key as an import leaves them; returns the certificate's id."""
        text = ''.join(pem(c) for c in (self.leaf, *inline))
        row = Certificate(refid=str(uuid.uuid4()), descr=dn(self.leaf)[3:], caref=caref,
                          crt=base64.b64encode(text.encode()).decode(), prv=_stored(self.leaf_key),
                          subject=dn(self.leaf), subject_cn=dn(self.leaf)[3:], issuer=dn(self.inter),
                          serial_number=str(self.leaf.serial_number),
                          valid_from=self.leaf.not_valid_before_utc.replace(tzinfo=None),
                          valid_to=self.leaf.not_valid_after_utc.replace(tzinfo=None), source='import')
        db.session.add(row)
        db.session.commit()
        self.cert_ids.append(row.id)
        return row.id

    def enrol(self, username='admin'):
        """The leaf as an mTLS enrolment of *username*; returns the enrolment's id."""
        row = AuthCertificate(user_id=User.query.filter_by(username=username).first().id,
                              cert_serial=str(self.leaf.serial_number), cert_subject=dn(self.leaf),
                              cert_issuer=dn(self.inter), cert_fingerprint='', name=f'enrol-{self.tag}', enabled=True)
        db.session.add(row)
        db.session.commit()
        return row.id


def _stored(key):
    return encrypt_private_key(base64.b64encode(key_pem(key).encode()).decode())
