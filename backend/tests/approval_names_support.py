"""Policies by name pattern, requests and certificates for the tests of what an approval is about."""
import base64
import contextlib
import json
import uuid
from datetime import datetime, timedelta, timezone

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.x509.oid import NameOID

from models import Group, db
from models.policy import ApprovalRequest, CertificatePolicy

SANDBOX, PROD = '*.sandbox.test', '*.prod.test'
BOTH = ['bob.sandbox.test', 'db.prod.test']


def tag():
    return uuid.uuid4().hex[:8]


@contextlib.contextmanager
def policies_of(app, ca_id, *wanted, operations=('issuance', 'renewal', 'revocation'), **columns):
    """Approval policies by priority, each ``(pattern, votes, group)`` (*group*: a number naming one of this
    call, or None); yields their ids. They, their requests and their groups are removed afterwards."""
    groups, ids = {}, []
    with app.app_context():
        for number in sorted({g for _p, _v, g in wanted if g is not None}):
            row = Group(name=f'names-{tag()}')
            db.session.add(row)
            db.session.flush()
            groups[number] = row.id
        for priority, (pattern, votes, group) in enumerate(wanted, 1):
            row = CertificatePolicy(
                name=f'names-{priority}-{tag()}', ca_id=ca_id, requires_approval=True, is_active=True,
                min_approvers=votes, approval_group_id=groups.get(group), priority=priority, notify_on_violation=False,
                rules=json.dumps({'san_restrictions': {'dns_pattern': pattern}} if pattern else {}))
            row.set_operations(list(operations))
            for name, value in columns.items():
                setattr(row, name, value)
            db.session.add(row)
            db.session.flush()
            ids.append(row.id)
        db.session.commit()
    try:
        yield ids
    finally:
        with app.app_context():
            ApprovalRequest.query.filter(ApprovalRequest.policy_id.in_(ids)).delete(synchronize_session=False)
            CertificatePolicy.query.filter(CertificatePolicy.id.in_(ids)).delete(synchronize_session=False)
            Group.query.filter(Group.id.in_(list(groups.values()))).delete(synchronize_session=False)
            db.session.commit()


def held(app, ids):
    """How many requests wait under each policy."""
    with app.app_context():
        return [ApprovalRequest.query.filter_by(policy_id=i).count() for i in ids]


def summary_of(client, approval_id):
    r = client.get(f'/api/v2/approvals/{approval_id}')
    assert r.status_code == 200, r.data
    return r.get_json()['data']['request_summary']


def queued(response):
    assert response.status_code == 200, response.data
    assert response.get_json()['data']['approval_required'], response.data
    return response.get_json()['data']['approval_id']


def approve(client, approval_id):
    r = client.post(f'/api/v2/approvals/{approval_id}/approve', json={'comment': 'ok'})
    assert r.status_code == 200, r.data
    body = r.get_json()['data']
    assert body.get('certificate_issued') is True, body
    return body


def subject(*cns, **others):
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn) for cn in cns]
                     + [x509.NameAttribute(getattr(NameOID, oid), value) for oid, value in others.items()])


def csr_of(key, name, sans=()):
    builder = x509.CertificateSigningRequestBuilder().subject_name(name)
    if sans:
        builder = builder.add_extension(x509.SubjectAlternativeName(list(sans)), critical=not list(name))
    return builder.sign(key, hashes.SHA256())


def pem(obj):
    return obj.public_bytes(serialization.Encoding.PEM).decode()


def uploaded(client, csr):
    r = client.post('/api/v2/csrs/upload', json={'name': tag(), 'pem': pem(csr)})
    assert r.status_code in (200, 201), r.data
    return r.get_json()['data']['id']


def certificate_row(key, name, sans=(), ca_refid=None, **columns):
    """A stored certificate of *name* (self-signed: only its names matter), not yet added to the session."""
    from models import Certificate
    now = datetime.now(timezone.utc)
    builder = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
               .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(days=1))
               .not_valid_after(now + timedelta(days=30)))
    if sans:
        builder = builder.add_extension(x509.SubjectAlternativeName(list(sans)), critical=False)
    cert = builder.sign(key, hashes.SHA256())
    return Certificate(refid=str(uuid.uuid4()), descr='names', caref=ca_refid, serial_number=str(cert.serial_number),
                       crt=base64.b64encode(pem(cert).encode()).decode(), subject=name.rfc4514_string(), **columns)
