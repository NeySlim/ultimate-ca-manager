"""A random park for the report tests: every kind of row the reports tell apart."""
import base64
import json
import random
import subprocess
import tempfile
import uuid
from datetime import datetime, timedelta
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed448, ed25519, rsa
from cryptography.x509.oid import NameOID
from sqlalchemy import insert

from models import CA, AuditLog, Certificate, db
from tests.dashboard_pem import self_signed, sha1_rsa
from utils import key_algorithms

PREFIX = 'eqr-'


def pems():
    """Certificate PEM (base64) per kind of key and signature."""
    def rsa_pem(bits, algorithm=hashes.SHA256()):
        return self_signed(rsa.generate_private_key(public_exponent=65537, key_size=bits), algorithm)
    out = {
        'rsa1024': rsa_pem(1024), 'rsa2048': rsa_pem(2048), 'rsa3072': rsa_pem(3072, hashes.SHA384()),
        'rsa4096': rsa_pem(4096, hashes.SHA512()), 'rsa224': rsa_pem(2048, hashes.SHA224()), 'sha1': sha1_rsa(),
        'p256': self_signed(ec.generate_private_key(ec.SECP256R1())),
        'p384': self_signed(ec.generate_private_key(ec.SECP384R1()), hashes.SHA384()),
        'p521': self_signed(ec.generate_private_key(ec.SECP521R1()), hashes.SHA512()),
        'bp256': self_signed(ec.generate_private_key(ec.BrainpoolP256R1())),
        'k256': self_signed(ec.generate_private_key(ec.SECP256K1())),
        'ed25519': self_signed(ed25519.Ed25519PrivateKey.generate()),
        'ed448': self_signed(ed448.Ed448PrivateKey.generate(), None),
    }
    out['sm2'] = sm2()
    for label in ('ML-DSA-44', 'ML-DSA-65', 'ML-DSA-87', 'SLH-DSA-SHA2-128s'):
        if key_algorithms.get(label) is not None:
            out[label.lower()] = self_signed(key_algorithms.generate(label), None)
    return out


def sm2():
    """A key pyca cannot load, whose ``key_algo`` does not spell its ``key_type``."""
    with tempfile.TemporaryDirectory() as tmp:
        out, key = Path(tmp) / 'c.pem', str(Path(tmp) / 'k.pem')
        for command in (['genpkey', '-algorithm', 'SM2', '-out', key],
                        ['req', '-x509', '-key', key, '-sm3', '-out', str(out), '-subj', '/CN=sm2.example',
                         '-days', '30']):
            subprocess.run(['openssl', *command], check=True, capture_output=True)
        return base64.b64encode(out.read_bytes()).decode()


def csrs():
    """CSR PEM (base64) per kind of key and signature."""
    def csr(key, algorithm=hashes.SHA256()):
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'csr.example')])
        if isinstance(key, (ed25519.Ed25519PrivateKey, ed448.Ed448PrivateKey)):
            algorithm = None
        built = x509.CertificateSigningRequestBuilder().subject_name(name).sign(key, algorithm)
        return base64.b64encode(built.public_bytes(serialization.Encoding.PEM)).decode()
    return {
        'csr_rsa2048': csr(rsa.generate_private_key(public_exponent=65537, key_size=2048)),
        'csr_rsa4096': csr(rsa.generate_private_key(public_exponent=65537, key_size=4096), hashes.SHA512()),
        'csr_p256': csr(ec.generate_private_key(ec.SECP256R1())),
        'csr_p384': csr(ec.generate_private_key(ec.SECP384R1()), hashes.SHA384()),
        'csr_ed25519': csr(ed25519.Ed25519PrivateKey.generate()),
    }


def _offsets(rnd, now):
    """valid_to: the limits to the second, then random dates."""
    second = timedelta(seconds=1)
    for days in (0, 7, 30, 31):
        for delta in (-second, timedelta(0), second):
            yield now + timedelta(days=days) + delta
    yield None
    yield datetime(9999, 12, 31, 23, 59, 59)
    i = 0
    while True:
        i += 1
        span = rnd.choice([(-900, -1), (-1, 1), (1, 7), (7, 31), (31, 900)])
        yield now + timedelta(seconds=rnd.uniform(*span) * 86400, microseconds=i)


LIFETIMES = [1, 6, 7, 8, 30, 90, 91, 365, 366, 398, 399, 400, 730, 731, 825, 826, 827, 900]


def certificate_rows(seed, now, n, certs, requests, carefs):
    """*n* rows as dicts of Certificate columns; the same seed gives the same park."""
    rnd = random.Random(seed)
    uid = lambda: str(uuid.UUID(int=rnd.getrandbits(128)))  # noqa: E731
    ends = _offsets(rnd, now)
    rows = []
    for i in range(n):
        valid_to = next(ends)
        lifetime = timedelta(days=rnd.choice(LIFETIMES)) + rnd.choice(
            [timedelta(0), timedelta(0), timedelta(seconds=-1), timedelta(seconds=1)])
        valid_from = None if valid_to is None or rnd.random() < .05 else \
            max(datetime(1, 1, 2), valid_to - lifetime)
        is_csr = rnd.random() < .12
        revoked = rnd.choice([False] * 10 + [True, True, None])
        row = dict(
            refid=uid(), descr=f'{PREFIX}{seed}-{i}', caref=rnd.choice(carefs + [None, None]),
            csr=None, crt=None, prv=rnd.choice([None, 'key']),
            cert_type=rnd.choice([None, 'server_cert', 'usr_cert', 'ca', 'Root', 'Intermediate']),
            subject=rnd.choice([f'CN=host{i}.example', f'CN=a\\,b{i},O=x', 'O=nocn', None]),
            issuer=rnd.choice([None, 'CN=Issuer', 'CN=A very long issuer name over twenty two characters']),
            serial_number=str(seed * 1_000_000 + i + 1), valid_from=valid_from, valid_to=valid_to,
            san_dns=rnd.choice([None, '', '[]', '["a.example"]', 'null', '["a.example", "b.example"]']),
            san_ip=rnd.choice([None, '[]', '["10.0.0.1"]']),
            san_email=rnd.choice([None, None, '["a@b.example"]']),
            san_uri=rnd.choice([None, None, '[]', '["urn:x"]']),
            san_upn=rnd.choice([None, None, '["u@b.example"]']),
            source=rnd.choice([None, '', 'manual', 'acme', 'scep', 'est', 'wstep', 'import', 'acme_client']),
            revoked=revoked,
            revoked_at=now - timedelta(days=rnd.uniform(0.1, 90), microseconds=i) if revoked else None,
            revoke_reason=rnd.choice([None, 'superseded', 'keyCompromise']) if revoked else None,
            archived=rnd.random() < .1, version_of_id=rnd.choice([None] * 12 + [999_999]),
            created_at=now - timedelta(days=rnd.uniform(0, 500)))
        if is_csr:
            row['csr'] = requests[rnd.choice(sorted(requests))]
            row['valid_from'] = row['valid_to'] = None
        elif rnd.random() < .01:
            row['crt'] = ''
        else:
            row['crt'] = certs[rnd.choice(sorted(certs))]
        rows.append(row)
    return rows


def add_park(seed, now, n, certs, requests, carefs):
    """Insert the park through the ORM (key_algo, key_bits and sig_hash follow crt); no commit."""
    made = []
    for row in certificate_rows(seed, now, n, certs, requests, carefs):
        crt, serial = row.pop('crt'), row.pop('serial_number')
        cert = Certificate(**row)
        if crt is not None:
            cert.crt = crt
        cert.serial_number = serial
        if row['csr']:
            cert.key_algo = None if seed % 2 else 'RSA 2048'
        made.append(cert)
    db.session.add_all(made)
    db.session.flush()
    # In every authority and in none: each sort of row the columns do not describe
    odd = []
    unreadable = base64.b64encode(b'not a certificate').decode()  # key_algo stays, key_bits does not
    for i, caref in enumerate([*carefs, None]):
        for sort, (crt, key_algo) in enumerate((
                (certs['sm2'], 'SM2'), (certs['p256'], None), (certs['rsa2048'], 'HOMEBREW 1'), (None, None),
                (unreadable, 'RSA 2048'), (unreadable, 'EC P-256'), (unreadable, 'DSA 2048'),
                (unreadable, 'Ed25519'))):
            cert = Certificate(refid=str(uuid.uuid4()), descr=f'{PREFIX}{seed}-odd-{i}-{sort}', caref=caref,
                               subject=f'CN=odd{i}{sort}.example', source='manual', revoked=False,
                               valid_to=now + timedelta(days=3 + sort, hours=i),
                               valid_from=now - timedelta(days=30 * (i + 1)),
                               csr=requests['csr_p384'] if crt is None else None)
            if crt is not None:
                cert.crt = crt
            cert.serial_number = str(seed * 1_000_000 + 900_000 + 10 * i + sort)
            cert.key_algo = key_algo
            odd.append(cert)
    db.session.add_all(odd)
    db.session.flush()
    return made + odd


def add_authorities():
    """Two roots and two intermediates; their refids, and ids."""
    keys = [ec.generate_private_key(ec.SECP256R1()), rsa.generate_private_key(public_exponent=65537, key_size=2048)]
    made = []
    for i in range(4):
        key = keys[i % 2]
        parent = made[i - 2] if i >= 2 else None
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f'{PREFIX}CA {i}')])
        issuer_key = keys[i % 2]
        issuer = name if parent is None else x509.Name(
            [x509.NameAttribute(NameOID.COMMON_NAME, f'{PREFIX}CA {i - 2}')])
        now = datetime(2026, 1, 1)
        cert = (x509.CertificateBuilder().subject_name(name).issuer_name(issuer).public_key(key.public_key())
                .serial_number(1000 + i).not_valid_before(now).not_valid_after(now + timedelta(days=3650))
                .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
                .sign(issuer_key, hashes.SHA256()))
        ca = CA(refid=str(uuid.uuid4()), descr=f'{PREFIX}CA {i}', caref=parent.refid if parent else None,
                crt=base64.b64encode(cert.public_bytes(serialization.Encoding.PEM)).decode(), prv='secret',
                subject=name.rfc4514_string(), issuer=issuer.rfc4514_string(), serial_number=str(1000 + i),
                valid_from=now, valid_to=now + timedelta(days=3650 if i < 3 else 30), revoked=False)
        db.session.add(ca)
        db.session.flush()
        made.append(ca)
    return made


def add_audit(seed, now, n=400):
    rnd = random.Random(seed)
    rows = []
    for i in range(n):
        when = now - timedelta(days=rnd.uniform(0, 45))
        if i < 3:
            when = now - timedelta(days=30) + timedelta(seconds=i - 1)
        rows.append(dict(
            timestamp=when, username=rnd.choice([None, '', 'alice', 'bob', 'carol']),
            action=rnd.choice(['login_failed', 'login_success', 'create', 'revoke', 'export']),
            resource_type=rnd.choice([None, 'certificate']), resource_id=f'{PREFIX}{i}',
            success=True, details='eqr', foreign_resource=False))
    db.session.execute(insert(AuditLog.__table__), rows)


def cleanup():
    AuditLog.query.filter(AuditLog.details == 'eqr').delete(synchronize_session=False)
    Certificate.query.filter(Certificate.descr.like(f'{PREFIX}%')).delete(synchronize_session=False)
    CA.query.filter(CA.descr.like(f'{PREFIX}%')).delete(synchronize_session=False)
    db.session.commit()


def json_list(value):
    return json.loads(value)
