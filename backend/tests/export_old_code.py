"""The export routes' bodies as they were before they read in slices: the oracle of
tests/test_export_same_bytes.py. Copied, not maintained; each returns ``(headers, body)``."""
import base64
import csv
import io
import json

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.serialization import pkcs7

from models import AuditLog, CertificateTemplate
from models.truststore import TrustedCertificate
from services.audit.query import AuditQueryMixin
from utils.cert_status import issued_certificates
from utils.csv_cells import csv_dict, csv_row
from utils.export_pems import readable_pems, skipped_headers
from utils.sanitize import content_disposition
from utils.trust_pem import certificate_blocks


def _p7b_from_pems(pems):
    certs = []
    for pem in pems:
        if pem:
            certs.extend(x509.load_pem_x509_certificates(pem if isinstance(pem, bytes) else pem.encode()))
    return pkcs7.serialize_certificates(certs, serialization.Encoding.DER)


def certificates(fmt, scope):
    certs = issued_certificates(scope=scope).all()
    pems, skipped = readable_pems(((c.id, c.crt) for c in certs))
    headers = dict(skipped_headers(skipped))
    if fmt == 'pem':
        headers['Content-Disposition'] = 'attachment; filename="certificates.pem"'
        headers['Content-Type'] = 'application/x-pem-file'
        return headers, b''.join(pem if pem.endswith(b'\n') else pem + b'\n' for pem in pems)
    headers['Content-Disposition'] = 'attachment; filename="certificates.p7b"'
    headers['Content-Type'] = 'application/x-pkcs7-certificates'
    return headers, _p7b_from_pems(pems)


def audit(fmt, limit, **filters):
    query = AuditQueryMixin._filtered_query(date_from=None, date_to=None, **filters)
    logs = query.order_by(AuditLog.timestamp.desc()).limit(limit).all()
    headers = {'Content-Disposition': f'attachment; filename=audit_logs.{fmt}'}
    if fmt == 'json':
        headers['Content-Type'] = 'application/json'
        return headers, json.dumps([log.to_dict() for log in logs], indent=2, default=str).encode()
    headers['Content-Type'] = 'text/csv; charset=utf-8'
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(['id', 'timestamp', 'username', 'action', 'resource_type', 'resource_id', 'details',
                     'ip_address', 'success', 'foreign_resource'])
    for log in logs:
        writer.writerow(csv_row([log.id, log.timestamp, log.username, log.action, log.resource_type,
                                 log.resource_id, log.details, log.ip_address, log.success,
                                 bool(log.foreign_resource)]))
    return headers, output.getvalue().encode()


def discovery(fmt, **filters):
    """``(headers, body, audit details)``."""
    from services.discovery_service import DiscoveryService
    items, total = DiscoveryService().get_all(limit=10000, offset=0, **filters)
    headers = {'Content-Disposition': f'attachment; filename=discovered_certificates.{fmt}'}
    if fmt == 'json':
        headers['Content-Type'] = 'application/json'
        return headers, json.dumps(items, indent=2, default=str).encode(), f'JSON export: {total} certificates'
    headers['Content-Type'] = 'text/csv; charset=utf-8'
    output = io.StringIO()
    fields = ['target', 'port', 'sni_hostname', 'dns_hostname', 'subject', 'issuer', 'serial_number',
              'not_before', 'not_after', 'fingerprint_sha256', 'status',
              'first_seen', 'last_seen', 'is_expired', 'days_until_expiry',
              'san_dns_names', 'san_ip_addresses', 'scan_error', 'protocol']
    writer = csv.DictWriter(output, fieldnames=fields, extrasaction='ignore')
    writer.writeheader()
    for item in items:
        row = dict(item)
        row['san_dns_names'] = ', '.join(row.get('san_dns_names') or [])
        row['san_ip_addresses'] = ', '.join(row.get('san_ip_addresses') or [])
        writer.writerow(csv_dict(row))
    return headers, output.getvalue().encode(), f'CSV export: {total} certificates'


def truststore(fmt, purposes=None, condition=None):
    purpose = '-'.join(purposes or ['all'])
    query = TrustedCertificate.query
    if purposes:
        query = query.filter(TrustedCertificate.purpose.in_(purposes))
    if condition is not None:
        query = query.filter(condition)
    certs = query.order_by(TrustedCertificate.name).all()
    pems, skipped = readable_pems(((c.id, c.certificate_pem) for c in certs), load=x509.load_pem_x509_certificate)
    headers = dict(skipped_headers(skipped))
    by_pem = {certificate_blocks(c.certificate_pem): c for c in certs if c.certificate_pem}
    if fmt == 'pem':
        lines = []
        for pem in pems:
            lines += [f'# {by_pem[pem].name}', pem.decode().strip(), '']
        headers['Content-Disposition'] = content_disposition(purpose, '-bundle.pem', fallback='all',
                                                             prefix='truststore-')
        headers['Content-Type'] = 'application/x-pem-file'
        return headers, '\n'.join(lines).encode()
    headers['Content-Disposition'] = content_disposition(purpose, '-bundle.p7b', fallback='all', prefix='truststore-')
    headers['Content-Type'] = 'application/x-pkcs7-certificates'
    return headers, pkcs7.serialize_certificates([x509.load_pem_x509_certificate(p) for p in pems],
                                                 serialization.Encoding.DER)


def templates():
    from api.v2.templates import _template_export_dict
    found = CertificateTemplate.query.filter_by(is_system=False).all()
    headers = {'Content-Disposition': 'attachment; filename="templates_export.json"',
               'Content-Type': 'application/json'}
    return headers, json.dumps([_template_export_dict(t) for t in found], indent=2).encode()


def decode(value):
    return base64.b64decode(value)
