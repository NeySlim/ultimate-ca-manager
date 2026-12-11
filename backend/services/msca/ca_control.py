"""CA control operations for Microsoft CA connections (#185 phase C).

Pending-request management (list / approve / deny) and a CA health snapshot,
over the WinRM admin channel. Health is assembled from stable, locale-neutral
sources (a marker-tagged service query plus the CA certificate and CRL that
UCM already fetches) rather than parsing localized ``certutil -CAInfo`` text.
"""
import csv
import io
import logging
import re

from models import db
from utils.datetime_utils import utc_isoformat
from utils.days_remaining import days_remaining
from models.msca import MicrosoftCA

logger = logging.getLogger(__name__)

_DISPOSITION_PENDING = 9

# certutil -view input columns for pending requests (English; CSV header is
# localized so we parse by position).
_PENDING_COLUMNS = "RequestId,RequesterName,CommonName,CertificateTemplate,SubmittedWhen"

_INT_RE = re.compile(r'^\d+$')


class MicrosoftCACAControlMixin:

    # --- Pending requests --------------------------------------------------

    @staticmethod
    def list_pending_requests(msca_id):
        """List certificate requests awaiting CA manager approval."""
        from .admin_channel import MicrosoftCAAdminChannelMixin, MSCAAdminChannelError

        msca = db.session.get(MicrosoftCA, msca_id)
        if not msca:
            raise MSCAAdminChannelError('Connection not found')
        if not MicrosoftCAAdminChannelMixin.admin_channel_available(msca):
            raise MSCAAdminChannelError('WinRM admin channel is not configured')

        config = MicrosoftCAAdminChannelMixin._config_arg(msca)
        restrict = f"Disposition={_DISPOSITION_PENDING}"
        script = (
            "$ErrorActionPreference='Stop';chcp 65001 | Out-Null;"
            f'certutil {config}-view -restrict "{restrict}" -out "{_PENDING_COLUMNS}" csv'
        )
        out = MicrosoftCAAdminChannelMixin._run_ps(msca, script)
        return MicrosoftCACAControlMixin._parse_pending_csv(out)

    @staticmethod
    def approve_request(msca_id, request_id, import_issued=True):
        """Approve (resubmit) a pending request; optionally import the issued cert."""
        from .admin_channel import MicrosoftCAAdminChannelMixin, MSCAAdminChannelError

        msca = db.session.get(MicrosoftCA, msca_id)
        if not msca:
            raise MSCAAdminChannelError('Connection not found')
        rid = MicrosoftCACAControlMixin._validate_request_id(request_id)
        config = MicrosoftCAAdminChannelMixin._config_arg(msca)
        script = (
            "$ErrorActionPreference='Stop';chcp 65001 | Out-Null;"
            f"certutil {config}-resubmit {rid}"
        )
        out = MicrosoftCAAdminChannelMixin._run_ps(msca, script)

        result = {'success': True, 'request_id': rid, 'output': out.strip()[-300:],
                  'imported_cert_id': None}

        # After approval the request is typically issued immediately; pull the
        # cert and import it so UCM tracks it.
        if import_issued:
            try:
                from .inventory import MicrosoftCAInventoryMixin
                pem = MicrosoftCAInventoryMixin._fetch_cert_pem(msca, rid)
                handled, own_id = (MicrosoftCACAControlMixin._claim_own_request(msca, rid, pem)
                                   if pem else (False, None))
                if handled:
                    result['imported_cert_id'] = own_id
                elif pem and not MicrosoftCACAControlMixin._request_serial_known(msca, rid, pem):
                    cert = MicrosoftCAInventoryMixin._import_inventory_cert(
                        msca, rid, None, pem
                    )
                    db.session.commit()
                    result['imported_cert_id'] = cert.id
                    # One certificate this approval just issued, unlike a bulk inventory import
                    from flask import g
                    from services.webhook_service import emit_cert_issued
                    emit_cert_issued(cert.to_dict(), ca_refid=cert.caref,
                                     actor=getattr(getattr(g, 'current_user', None), 'username', None))
            except Exception as e:
                # A claim left uncommitted would mark the request issued with no certificate
                db.session.rollback()
                logger.warning(
                    f"MS CA '{msca.name}': approved request {rid} but import failed: {e}"
                )
                result['import_error'] = str(e)[:200]

        logger.info(f"MS CA '{msca.name}' approved pending request {rid}")
        return result

    @staticmethod
    def _claim_own_request(msca, rid, pem):
        """Import the certificate of a request UCM submitted into that request's row,
        with its event. Returns (handled, cert_id): handled is False only for a request
        UCM did not submit; a claim lost to a poll is handled, cert_id possibly None.
        A row whose CSR was deleted is still UCM's: completing it avoids a second row."""
        from models.msca import MSCARequest
        req = (MSCARequest.query
               .filter(MSCARequest.msca_id == msca.id, MSCARequest.request_id == rid)
               .order_by(MSCARequest.id.desc()).first())
        if req is None:
            return False, None
        outcome, cert_id = MicrosoftCACAControlMixin.complete_request(msca, req, pem)
        # A request closed as superseded no longer owns the certificate: import it as foreign
        return outcome != 'superseded', cert_id

    @staticmethod
    def complete_request(msca, req, pem, username=None):
        """Import the issued certificate into a request's row, claimed atomically so
        concurrent callers import once. Returns (outcome, cert_id): 'imported' by this
        call, 'lost' to another caller, or 'superseded' when the CSR was signed elsewhere
        (closure audited under *username*, else the request's user)."""
        from models import Certificate
        from models.msca import MSCARequest
        from .requests import MSCASignedElsewhere, SUPERSEDED, supersede
        claimed = (MSCARequest.query
                   .filter(MSCARequest.id == req.id, MSCARequest.cert_id.is_(None),
                           MSCARequest.status.notin_(('issued', SUPERSEDED)))
                   .update({MSCARequest.status: 'issued', MSCARequest.cert_pem: pem,
                            MSCARequest.disposition_message: None},
                           synchronize_session=False))
        if claimed != 1:
            db.session.rollback()
            current = db.session.get(MSCARequest, req.id)
            if current.status == SUPERSEDED:
                return 'superseded', None
            return 'lost', current.cert_id
        from api.v2.msca import _import_signed_cert
        row = db.session.get(Certificate, req.csr_id) if req.csr_id else None
        try:
            _import_signed_cert(row, pem, msca, req.template, req.id)
        except MSCASignedElsewhere:
            db.session.rollback()
            supersede([req.id], username=username)
            return 'superseded', None
        return 'imported', db.session.get(MSCARequest, req.id).cert_id

    @staticmethod
    def deny_request(msca_id, request_id):
        """Deny a pending request on the CA."""
        from .admin_channel import MicrosoftCAAdminChannelMixin, MSCAAdminChannelError

        msca = db.session.get(MicrosoftCA, msca_id)
        if not msca:
            raise MSCAAdminChannelError('Connection not found')
        rid = MicrosoftCACAControlMixin._validate_request_id(request_id)
        config = MicrosoftCAAdminChannelMixin._config_arg(msca)
        script = (
            "$ErrorActionPreference='Stop';chcp 65001 | Out-Null;"
            f"certutil {config}-deny {rid}"
        )
        out = MicrosoftCAAdminChannelMixin._run_ps(msca, script)
        logger.info(f"MS CA '{msca.name}' denied pending request {rid}")
        return {'success': True, 'request_id': rid, 'output': out.strip()[-300:]}

    # --- CA health ---------------------------------------------------------

    @staticmethod
    def ca_health(msca_id):
        """Assemble a CA health snapshot from locale-neutral sources."""
        from .admin_channel import MicrosoftCAAdminChannelMixin, MSCAAdminChannelError
        from .connection import MicrosoftCAConnectionMixin

        msca = db.session.get(MicrosoftCA, msca_id)
        if not msca:
            raise MSCAAdminChannelError('Connection not found')
        if not MicrosoftCAAdminChannelMixin.admin_channel_available(msca):
            raise MSCAAdminChannelError('WinRM admin channel is not configured')

        health = {'certsvc_status': None, 'ca_cert': None, 'crl': None,
                  'pending_count': None, 'warnings': []}

        # 1) Service status via a UCM-tagged marker (stable across locales).
        try:
            script = ("$ErrorActionPreference='SilentlyContinue';chcp 65001 | Out-Null;"
                      "$s=(Get-Service certsvc).Status;Write-Output \"UCM_CERTSVC=$s\"")
            out = MicrosoftCAAdminChannelMixin._run_ps(msca, script)
            m = re.search(r'UCM_CERTSVC=(\w+)', out)
            health['certsvc_status'] = m.group(1) if m else None
        except Exception as e:
            health['warnings'].append(f'service status unavailable: {str(e)[:120]}')

        # 2) CA certificate (fetched through the connector, parsed locally).
        try:
            from cryptography import x509
            from utils.datetime_utils import utc_now
            import base64
            client = MicrosoftCAConnectionMixin._get_client(msca)
            try:
                ca_pem = client.get_ca_cert(encoding='b64')
            finally:
                MicrosoftCAConnectionMixin._cleanup_client(client)
            if isinstance(ca_pem, bytes):
                ca_pem = ca_pem.decode('utf-8', errors='replace')
            if '-----BEGIN CERTIFICATE-----' in ca_pem:
                ca_cert = x509.load_pem_x509_certificate(ca_pem.encode())
            else:
                ca_cert = x509.load_der_x509_certificate(
                    base64.b64decode(ca_pem.replace('\r', '').replace('\n', ''))
                )
            not_after = ca_cert.not_valid_after_utc.replace(tzinfo=None)
            days_left = days_remaining(not_after)
            health['ca_cert'] = {
                'subject': ca_cert.subject.rfc4514_string(),
                'not_after': utc_isoformat(not_after),
                'days_until_expiry': days_left,
            }
            if days_left is not None and days_left < 90:
                health['warnings'].append(f'CA certificate expires in {days_left} days')
        except Exception as e:
            health['warnings'].append(f'CA certificate unavailable: {str(e)[:120]}')

        # 3) CRL freshness (reuse the CRL-sync fetcher + resolver).
        try:
            from .crl_sync import MicrosoftCACRLSyncMixin
            from utils.datetime_utils import utc_now
            crl_url = MicrosoftCACRLSyncMixin._resolve_crl_url(msca)
            crl = MicrosoftCACRLSyncMixin._fetch_crl(msca, crl_url)
            next_update = crl.next_update_utc.replace(tzinfo=None) if crl.next_update_utc else None
            health['crl'] = {
                'url': crl_url,
                'last_update': utc_isoformat(crl.last_update_utc),
                'next_update': utc_isoformat(next_update),
                'revoked_count': sum(1 for _ in crl),
                'expired': bool(next_update and next_update < utc_now()),
            }
            if health['crl']['expired']:
                health['warnings'].append('CRL is past its next-update time')
        except Exception as e:
            health['warnings'].append(f'CRL unavailable: {str(e)[:120]}')

        # 4) Pending request count (cheap; pending sets are small).
        try:
            health['pending_count'] = len(
                MicrosoftCACAControlMixin.list_pending_requests(msca_id)
            )
        except Exception as e:
            health['warnings'].append(f'pending count unavailable: {str(e)[:120]}')

        return health

    # --- Internals ---------------------------------------------------------

    @staticmethod
    def _validate_request_id(request_id):
        from .admin_channel import MSCAAdminChannelError
        s = str(request_id).strip()
        if not _INT_RE.match(s):
            raise MSCAAdminChannelError(f'Invalid request id: {request_id!r}')
        return int(s)

    @staticmethod
    def _parse_pending_csv(text):
        """Parse pending-request CSV by column position (headers localized)."""
        rows = []
        for i, cols in enumerate(csv.reader(io.StringIO(text))):
            if i == 0:  # localized header
                continue
            if len(cols) < 5:
                continue
            rid = cols[0].strip()
            if not _INT_RE.match(rid):
                continue
            rows.append({
                'request_id': int(rid),
                'requester_name': cols[1].strip(),
                'subject_cn': cols[2].strip(),
                'template': cols[3].strip(),
                'submitted_when': cols[4].strip(),
            })
        return rows

    @staticmethod
    def _request_serial_known(msca, request_id, pem):
        """True if the just-issued cert's serial is already in UCM."""
        try:
            from cryptography import x509
            from .inventory import MicrosoftCAInventoryMixin
            serial = x509.load_pem_x509_certificate(pem.encode()).serial_number
            return serial in MicrosoftCAInventoryMixin._known_serial_ints()
        except Exception:
            return False
