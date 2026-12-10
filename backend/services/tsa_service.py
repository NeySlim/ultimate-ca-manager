"""
RFC 3161 Time-Stamp Protocol (TSP) Service

Provides timestamping authority (TSA) functionality for document
and code signing verification. Uses asn1crypto for proper CMS/PKCS7 encoding.
"""
import hashlib
import logging
import uuid
from typing import Optional, Tuple

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.x509.oid import ExtendedKeyUsageOID, ExtensionOID

from asn1crypto import tsp, cms, core
from datetime import datetime, timezone

logger = logging.getLogger(__name__)


# RFC 5035 / RFC 3161 §2.4.2: register signing-certificate-v2 attribute OID
# into asn1crypto's CMS attribute map. asn1crypto >=1.5 ships ESSCertIDv2 and
# SigningCertificateV2 types but does not register the attribute OID itself.
_SIGNING_CERT_V2_OID = '1.2.840.113549.1.9.16.2.47'
if _SIGNING_CERT_V2_OID not in cms.CMSAttributeType._map:
    cms.CMSAttributeType._map[_SIGNING_CERT_V2_OID] = 'signing_certificate_v2'

    class _SetOfSigningCertificateV2(core.SetOf):
        _child_spec = tsp.SigningCertificateV2

    cms.CMSAttribute._oid_specs['signing_certificate_v2'] = _SetOfSigningCertificateV2

HASH_OIDS = {
    '2.16.840.1.101.3.4.2.1': 'sha256',
    '2.16.840.1.101.3.4.2.2': 'sha384',
    '2.16.840.1.101.3.4.2.3': 'sha512',
}

TST_INFO_OID = '1.2.840.113549.1.9.16.1.4'

HASH_CLASSES = {
    'sha256': hashes.SHA256,
    'sha384': hashes.SHA384,
    'sha512': hashes.SHA512,
}


import fips_mode
from utils import key_algorithms
from utils.cert_issuer import is_self_signed
from utils.cms_signed import signature_suite, signed_data
from utils.datetime_utils import utc_isoformat

# EdDSA stays out: UCM signs no RFC 8419 SignerInfo (Ed448 would need SHAKE256)
TSA_SIGNER_FAMILIES = ('RSA', 'EC', 'ML-DSA')


def tsa_signer_key_problem(public_key) -> Optional[str]:
    """Why *public_key* cannot sign timestamps, None when it can."""
    family = key_algorithms.family_for_public_key(public_key)
    label = key_algorithms.label_for_public_key(public_key)
    if family not in TSA_SIGNER_FAMILIES:
        reason = ' (EdDSA timestamps are not signed)' if family in ('ED25519', 'ED448') else ''
        return f'A TSA signer key must be RSA, ECDSA or ML-DSA, not {label or type(public_key).__name__}{reason}'
    # Same rule as the OCSP responder: FIPS mode signs with approved keys only
    if fips_mode.enabled() and not key_algorithms.fips_approved_for_key(public_key):
        return f'{label or family} keys are not approved for the TSA signer in FIPS mode'
    return None


def certificate_validity_problem(cert: x509.Certificate) -> Optional[str]:
    """Why *cert* cannot sign now (outside notBefore..notAfter), None when it can."""
    now = datetime.now(timezone.utc)
    if now < cert.not_valid_before_utc:
        return f'is not valid until {cert.not_valid_before_utc.isoformat()}'
    if now > cert.not_valid_after_utc:
        return f'expired at {cert.not_valid_after_utc.isoformat()}'
    return None


class TSAConfigurationError(ValueError):
    """Raised when the TSA signing certificate is not RFC 3161 compliant.

    `reason` is a coarse machine code (one of `TSA_SIGNER_REASONS`) safe to show
    an unprivileged caller; the message carries the detail and stays server-side.
    """

    def __init__(self, *args, reason: str = 'invalid'):
        super().__init__(*args)
        self.reason = reason


# Coarse, client-safe classes for a dedicated signer that cannot be used. The
# full TSAConfigurationError message (which can embed parse / key-loading
# exception text) is logged, never returned to a plain authenticated caller.
TSA_SIGNER_REASONS = ('expired', 'revoked', 'key_unavailable', 'invalid')


class TSAService:
    """RFC 3161 Timestamp Authority Service"""

    def __init__(self, tsa_cert: x509.Certificate, tsa_key, policy_oid: str = '1.2.3.4.1',
                 chain_certs: Optional[list] = None):
        self.validate_certificate(tsa_cert)
        self.tsa_cert = tsa_cert
        self.tsa_key = tsa_key
        self.policy_oid = policy_oid
        # Issuer chain of the signer, leaf-most first. Only a dedicated
        # end-entity signer (#312) sets this; with a CA-certificate signer it
        # stays empty so the emitted token is byte-for-byte what it was.
        self.chain_certs = list(chain_certs) if chain_certs else []
        # (failInfo, statusString) of the last rejection, for the audit trail
        self.last_rejection: Optional[Tuple[Optional[str], str]] = None

    @staticmethod
    def _require_dedicated_tsa_cert() -> bool:
        """Whether signing timestamps with a CA certificate is refused (RFC 3161 §2.3)."""
        return tsa_requires_dedicated_signer()

    @staticmethod
    def _accept_ca_signer_or_raise() -> None:
        """Compatibility path for signing timestamps with a CA's own certificate.

        A CA certificate is not an RFC 3161 §2.3 dedicated signer: it is refused
        unless the operator wrote tsa_require_dedicated_cert=false (kept by the
        upgrade from 2.x for a TSA that signed with its CA), then accepted with a warning.
        """
        if TSAService._require_dedicated_tsa_cert():
            raise TSAConfigurationError(
                'TSA is configured to sign with a CA certificate, but '
                'tsa_require_dedicated_cert is enabled. Issue a dedicated '
                'end-entity TSA certificate with a critical, exclusive '
                'timeStamping EKU (RFC 3161 §2.3).'
            )
        logger.warning(
            'TSA is signing with a CA certificate that is not a dedicated '
            'timeStamping signer. The /tsa endpoint is unauthenticated, so this '
            'makes the CA private key an anonymous signing oracle over '
            'caller-supplied content. Issue a dedicated TSA certificate with a '
            'critical, exclusive timeStamping EKU (RFC 3161 §2.3), then turn '
            'tsa_require_dedicated_cert back on.'
        )

    @staticmethod
    def validate_certificate(tsa_cert: x509.Certificate) -> None:
        """Validate the TSA signer. RFC 3161 §2.3 wants a dedicated end-entity
        certificate (critical, exclusive timeStamping EKU). A CA certificate (a root
        carries no EKU, a constrained sub-CA one without timeStamping, #309) is
        accepted with a warning only while tsa_require_dedicated_cert is off; an
        end-entity certificate lacking the timeStamping EKU is always refused."""
        try:
            bc = tsa_cert.extensions.get_extension_for_oid(
                ExtensionOID.BASIC_CONSTRAINTS
            )
            is_ca = bool(bc.value.ca)
        except x509.ExtensionNotFound:
            is_ca = False

        try:
            eku_extension = tsa_cert.extensions.get_extension_for_oid(
                ExtensionOID.EXTENDED_KEY_USAGE
            )
        except x509.ExtensionNotFound:
            if is_ca:
                TSAService._accept_ca_signer_or_raise()
                return
            raise TSAConfigurationError(
                'TSA certificate is missing the timeStamping EKU'
            )

        eku_oids = set(eku_extension.value)
        if ExtendedKeyUsageOID.TIME_STAMPING not in eku_oids:
            # A constrained sub-CA carries an EKU that does not list
            # timeStamping; treat it like any other CA signer (#309). An
            # end-entity certificate without timeStamping is still refused.
            if is_ca:
                TSAService._accept_ca_signer_or_raise()
                return
            raise TSAConfigurationError(
                'TSA certificate does not include the timeStamping EKU'
            )
        if not eku_extension.critical or eku_oids != {ExtendedKeyUsageOID.TIME_STAMPING}:
            logger.warning(
                'TSA certificate timeStamping EKU should be critical and exclusive '
                '(RFC 3161 §2.3); accepting for compatibility.'
            )

    def process_request(self, tsp_request_der: bytes) -> Tuple[bytes, int]:
        """Process a TimeStampReq and return a TimeStampResp."""
        try:
            # strict refuses trailing bytes; .native forces the lazy parse of every field
            req = tsp.TimeStampReq.load(tsp_request_der, strict=True)
            req.native
        except (ValueError, TypeError) as e:
            logger.warning('TSA request refused: malformed TimeStampReq: %s',
                           str(e).splitlines()[0] if str(e) else type(e).__name__)
            return self._error_resp('rejection', 'bad_data_format',
                                    'Malformed TimeStampReq'), 200

        try:
            version = req['version'].native
            if version != 'v1':
                # RFC 3161 §2.4.2: rejection + badRequest(2)
                return self._error_resp('rejection', 'bad_request',
                                        'Unsupported version'), 200

            msg_imprint = req['message_imprint']
            hash_oid = msg_imprint['hash_algorithm']['algorithm'].dotted
            if hash_oid not in HASH_OIDS:
                # RFC 3161 §2.4.2: rejection + badAlg(0)
                return self._error_resp('rejection', 'bad_alg',
                                        f'Unsupported hash: {hash_oid}'), 200

            # RFC 3161 §2.4.1: when reqPolicy is set the TSA must issue the
            # token under that policy or reject. Issuing under the requested
            # policy keeps clients with pinned policies (openssl ts -tspolicy,
            # code-signing configs) working, as pre-2.200 releases did.
            requested_policy = req['req_policy'].native
            token_policy = requested_policy if requested_policy is not None else self.policy_oid

            # RFC 3161 §2.4.1: UCM recognizes no request extension, and one it does
            # not recognize gets no token whether it is critical or not
            extensions = req['extensions']
            if extensions.native:
                return self._error_resp(
                    'rejection',
                    'unaccepted_extensions',
                    f"Unsupported extension: {extensions[0]['extn_id'].dotted}",
                ), 200

            digest = msg_imprint['hashed_message'].native
            # RFC 3161 §2.4.1: hashed_message length MUST match hash algorithm
            expected_len = {'sha256': 32, 'sha384': 48, 'sha512': 64}[HASH_OIDS[hash_oid]]
            if len(digest) != expected_len:
                return self._error_resp('rejection', 'bad_data_format',
                                        'Message imprint length mismatch'), 200

            nonce = req['nonce'].native if req['nonce'].native is not None else None
            cert_req = req['cert_req'].native

            tst_info = self._build_tst_info(msg_imprint, nonce, policy_oid=token_policy)
            tst_info_der = tst_info.dump()

            response_der = self._build_signed_response(
                tst_info_der, cert_req, HASH_OIDS[hash_oid]
            )
            return response_der, 200

        except Exception as e:
            logger.error(f"TSA request processing error: {e}", exc_info=True)
            return self._error_resp('rejection', 'system_failure',
                                    'Internal error'), 200

    def _build_tst_info(self, message_imprint: tsp.MessageImprint,
                        nonce: Optional[int] = None,
                        policy_oid: Optional[str] = None) -> tsp.TSTInfo:
        """Build TSTInfo (RFC 3161 §2.4.2)"""
        serial = uuid.uuid4().int >> 64  # Unique serial, no collision across workers
        # Whole seconds, with the 1 s accuracy that precision supports (§2.4.2)
        now = datetime.now(timezone.utc).replace(microsecond=0)

        info = tsp.TSTInfo({
            'version': 'v1',
            'policy': policy_oid or self.policy_oid,
            # §2.4.2 MUST: the request's imprint as sent, absent or NULL parameters kept
            'message_imprint': message_imprint,
            'serial_number': serial,
            'gen_time': now,
            'accuracy': {'seconds': 1},
        })

        if nonce is not None:
            info['nonce'] = core.Integer(nonce)

        return info

    def _build_signed_response(
        self,
        tst_info_der: bytes,
        include_certs: bool,
        message_imprint_hash: str,
    ) -> bytes:
        """Build TimeStampResp wrapping a CMS SignedData."""
        public_key = self.tsa_key.public_key()
        problem = tsa_signer_key_problem(public_key)
        if problem:
            raise ValueError(problem)
        # PKCS#1 v1.5 even under an RSA-PSS CA: `openssl ts -verify` goes through
        # OpenSSL's PKCS7 code, which verifies v1.5 only. ML-DSA digests with SHA-512.
        suite = signature_suite(
            self.tsa_key, message_imprint_hash if message_imprint_hash in HASH_CLASSES else 'sha256',
            pss=False, null_digest_params=True,
        )
        # RFC 3161 §2.4.2 + RFC 5035: ESSCertIDv2 binds the TSA certificate to the signature
        cert_der = self.tsa_cert.public_bytes(serialization.Encoding.DER)
        signing_cert_v2 = tsp.SigningCertificateV2({'certs': [tsp.ESSCertIDv2({
            'hash_algorithm': {'algorithm': 'sha256'},
            'cert_hash': hashlib.sha256(cert_der).digest(),
        })]})
        # RFC 3161 §2.4.2: certificates only when the client asked (certReq), with a
        # dedicated signer's issuer chain (#312)
        token = signed_data(
            TST_INFO_OID, tst_info_der, self.tsa_key, self.tsa_cert, suite=suite,
            signed_attrs=[{'type': 'signing_certificate_v2', 'values': [signing_cert_v2]}],
            extra_certs=self.chain_certs, include_certs=include_certs,
        )
        content_info = cms.ContentInfo.load(token)

        resp = tsp.TimeStampResp({
            'status': {'status': 'granted'},
            'time_stamp_token': content_info,
        })

        return resp.dump()

    @staticmethod
    def issued_token_metadata(response_der: bytes) -> Optional[dict]:
        """Return serial and policy from a granted response, otherwise None."""
        try:
            response = tsp.TimeStampResp.load(response_der)
            status = response['status']['status'].native
        except ValueError:
            # asn1crypto marks time_stamp_token as required and therefore
            # rejects RFC-compliant status-only error responses.
            return None
        if status not in ('granted', 'granted_with_mods'):
            return None
        token = response['time_stamp_token']
        # Never .native on the token: asn1crypto cannot parse an ML-DSA key in its certificates
        if isinstance(token, core.Void):
            return None
        tst_info = token['content']['encap_content_info']['content'].parsed
        return {
            'serial': tst_info['serial_number'].native,
            'policy_oid': tst_info['policy'].dotted,
        }

    def _error_resp(self, status: str, fail_info: Optional[str], message: str) -> bytes:
        """Build error TimeStampResp (PKIStatusInfo only, no token).

        RFC 3161 §2.4.2: TimeStampResp ::= SEQUENCE {
            status         PKIStatusInfo,
            timeStampToken TimeStampToken OPTIONAL
        }
        On error, timeStampToken is omitted entirely. PKIFailureInfo (BIT STRING)
        carries the specific failure reason: badAlg(0), badRequest(2),
        badDataFormat(5), timeNotAvailable(14), unacceptedPolicy(15),
        unacceptedExtension(16), addInfoNotAvailable(17), systemFailure(25).
        """
        self.last_rejection = (fail_info, message)
        psi_fields = {
            'status': status,
            'status_string': [message],
        }
        if fail_info:
            psi_fields['fail_info'] = {fail_info}
        status_info = tsp.PKIStatusInfo(psi_fields)
        # asn1crypto's TimeStampResp schema marks time_stamp_token as
        # required, so we hand-build the SEQUENCE wrapper with PKIStatusInfo
        # as the only element (which is RFC-compliant).
        status_der = status_info.dump()
        total_len = len(status_der)
        if total_len < 128:
            return b'\x30' + bytes([total_len]) + status_der
        if total_len < 256:
            return b'\x30\x81' + bytes([total_len]) + status_der
        return b'\x30\x82' + total_len.to_bytes(2, 'big') + status_der


# ---------------------------------------------------------------------------
# Dedicated end-entity signer (#312)
#
# tsa_require_dedicated_cert (RFC 3161 §2.3) had no way to actually supply a
# dedicated signer: /tsa always signed with the configured CA's own
# certificate. tsa_signer_cert_refid points the signer at an already-issued
# UCM certificate carrying the timeStamping EKU. Resolution is by refid so an
# in-place renewal (stable refid since 2.214) is picked up automatically.
#
# When the key is unset, behaviour is byte-for-byte the post-#311 CA-signer
# path: none of the code below runs.
# ---------------------------------------------------------------------------

SIGNER_CONFIG_KEY = 'tsa_signer_cert_refid'


def configured_signer_refid() -> str:
    """Configured dedicated-signer refid, stripped, or '' when unset: what /tsa, the
    configuration API and the overview read the setting through."""
    try:
        from models import SystemConfig
        cfg = SystemConfig.query.filter_by(key=SIGNER_CONFIG_KEY).first()
        return (cfg.value or '').strip() if cfg and cfg.value else ''
    except Exception:
        return ''


def _load_issuer_chain(caref: Optional[str]) -> list:
    """Issuer chain (leaf-most CA first) for the signer's issuing CA, or []."""
    if not caref:
        return []
    try:
        from services.ca.ca_operations import CAOperationsMixin
        from cryptography.hazmat.backends import default_backend
        pems = CAOperationsMixin.get_certificate_chain(caref)
    except Exception:
        return []
    chain = []
    for pem in pems:
        try:
            data = pem.encode() if isinstance(pem, str) else pem
            chain.append(x509.load_pem_x509_certificate(data, default_backend()))
        except Exception:
            continue
    return chain


def _load_signer_certificate(refid: str):
    """Resolve a dedicated TSA signer refid to (record, cert, key, chain).

    Raises TSAConfigurationError with an explicit reason when the configured
    signer cannot be used. The caller MUST fail hard on that (503, explicit
    log line) and never fall back to the CA certificate: the signer is an
    ordinary UCM certificate covered by the standard expiry alerts and
    in-place auto-renewal, which are the intended safety net.
    """
    import base64
    from cryptography.hazmat.backends import default_backend
    from cryptography.hazmat.primitives.serialization import load_pem_private_key

    from models import Certificate

    record = Certificate.query.filter_by(refid=refid).first()
    if record is None:
        raise TSAConfigurationError(
            f'configured TSA signer certificate {refid!r} was not found',
            reason='invalid',
        )
    if record.revoked:
        raise TSAConfigurationError(
            f'configured TSA signer certificate {refid!r} is revoked',
            reason='revoked',
        )
    # A revoked issuing CA (or ancestor) breaks the signer's chain (#343):
    # new timestamps would carry a chain relying parties reject
    from models import CA
    issuing_ca = CA.query.filter_by(refid=record.caref).first() if record.caref else None
    if issuing_ca is not None and issuing_ca.revoked_in_chain:
        from utils.signing_ca import chain_refusal
        raise TSAConfigurationError(
            chain_refusal(issuing_ca,
                          f'configured TSA signer certificate {refid!r} was issued by a revoked CA ({issuing_ca.descr})',
                          f'configured TSA signer certificate {refid!r} was issued by a CA that is, '
                          f'or sits under, a CA on hold ({issuing_ca.descr})')
            or f'configured TSA signer certificate {refid!r} was issued by a revoked CA ({issuing_ca.descr})',
            reason='revoked',
        )
    if not record.crt or not record.prv:
        raise TSAConfigurationError(
            f'configured TSA signer certificate {refid!r} has no private key '
            f'held by UCM',
            reason='key_unavailable',
        )

    try:
        cert = x509.load_pem_x509_certificate(
            base64.b64decode(record.crt), default_backend()
        )
    except Exception as exc:
        raise TSAConfigurationError(
            f'configured TSA signer certificate {refid!r} could not be parsed: {exc}',
            reason='invalid',
        )

    # Before the key load, which a FIPS provider fails for an unapproved key
    key_problem = tsa_signer_key_problem(cert.public_key())
    if key_problem:
        raise TSAConfigurationError(
            f'configured TSA signer certificate {refid!r}: {key_problem}', reason='invalid')

    now = datetime.now(timezone.utc)
    if now < cert.not_valid_before_utc:
        raise TSAConfigurationError(
            f'configured TSA signer certificate {refid!r} is not valid until '
            f'{cert.not_valid_before_utc.isoformat()}',
            reason='invalid',
        )
    if now > cert.not_valid_after_utc:
        raise TSAConfigurationError(
            f'configured TSA signer certificate {refid!r} expired at '
            f'{cert.not_valid_after_utc.isoformat()}',
            reason='expired',
        )

    try:
        from security.encryption import decrypt_private_key
        prv_pem = decrypt_private_key(record.prv)
    except ImportError:
        prv_pem = record.prv
    try:
        key = load_pem_private_key(
            base64.b64decode(prv_pem), password=None, backend=default_backend()
        )
    except Exception as exc:
        raise TSAConfigurationError(
            f'configured TSA signer certificate {refid!r} private key could '
            f'not be decrypted or loaded: {exc}',
            reason='key_unavailable',
        )

    # A dedicated end-entity signer without the timeStamping EKU is refused
    # here; validate_certificate only waves through CA certificates.
    TSAService.validate_certificate(cert)

    return record, cert, key, _load_issuer_chain(record.caref)


def load_configured_signer():
    """Return (cert, key, chain_certs) for the dedicated TSA signer, or None.

    None means no dedicated signer is configured; the caller keeps the
    historical CA-certificate behaviour unchanged. Raises
    TSAConfigurationError when a signer is configured but unusable.
    """
    refid = configured_signer_refid()
    if not refid:
        return None
    _record, cert, key, chain = _load_signer_certificate(refid)
    return cert, key, chain


def describe_configured_signer() -> dict:
    """Describe the configured dedicated signer for the config API. Never raises."""
    refid = configured_signer_refid()
    if not refid:
        return {'configured': False}

    try:
        record, cert, _key, chain = _load_signer_certificate(refid)
    except TSAConfigurationError as exc:
        info = {'configured': True, 'refid': refid, 'usable': False,
                'error': str(exc),
                'reason': getattr(exc, 'reason', 'invalid')}
        try:
            from models import Certificate
            record = Certificate.query.filter_by(refid=refid).first()
            if record is not None:
                info.update({
                    'descr': record.descr,
                    'subject': record.subject,
                    'serial': record.serial_number,
                    'not_after': utc_isoformat(record.valid_to),
                    'revoked': bool(record.revoked),
                })
        except Exception:
            pass
        return info

    last = chain[-1] if chain else None
    # A subordinate carrying its parent's DN does not end the chain (#475)
    chain_to_root = bool(last and is_self_signed(last))

    # RFC 3161 §2.3 grade: a critical, exclusive timeStamping EKU. Mirrors the
    # `eku_critical_exclusive` field the candidate list reports, so the TSA page
    # can flag a signer that a strict verifier will accept.
    eku_critical_exclusive = False
    try:
        eku = cert.extensions.get_extension_for_oid(ExtensionOID.EXTENDED_KEY_USAGE)
        eku_critical_exclusive = bool(eku.critical) and set(eku.value) == {
            ExtendedKeyUsageOID.TIME_STAMPING
        }
    except x509.ExtensionNotFound:
        pass

    return {
        'configured': True,
        'refid': refid,
        'usable': True,
        'descr': record.descr,
        'subject': record.subject,
        'subject_cn': record.subject_cn or record.common_name,
        'serial': record.serial_number,
        'not_after': cert.not_valid_after_utc.isoformat(),
        'revoked': False,
        'chain_len': len(chain),
        'chain_to_root': chain_to_root,
        'eku_critical_exclusive': eku_critical_exclusive,
    }


def tsa_requires_dedicated_signer() -> bool:
    """Whether /tsa refuses to sign with a CA certificate. Absent reads true; only the exact
    word false allows the CA, and a read that fails refuses it."""
    from services.settings_registry import effective
    return effective('tsa_require_dedicated_cert')


def tsa_is_enabled() -> bool:
    """Whether /tsa will serve timestamp requests, per the tsa_enabled row.

    Mirrors the grandfathering rule in api/tsa_protocol.py: the row did not
    exist before 2.200, so a missing row counts as enabled; only an existing
    row holding a non-true value disables the service. Callers that surface
    TSA health (the dashboard widget) must use this, not a bare value check,
    or they disagree with the protocol on a grandfathered install.

    Does not guard against a DB error: the protocol path relies on that
    propagating to its own handler (500), unchanged from before this helper
    existed. Callers that must not raise (the dashboard) wrap their own block.
    """
    from models import SystemConfig
    from services.tsa_upgrade import tsa_enabled_reads_on
    row = SystemConfig.query.filter_by(key='tsa_enabled').first()
    return tsa_enabled_reads_on(row is not None, row.value if row is not None else None)


def tsa_ca_certificate_path_ready() -> bool:
    """Whether the historical CA-certificate signing path can serve /tsa.

    Only meaningful when no dedicated signer is configured. Mirrors the gates
    in api/tsa_protocol.py: tsa_require_dedicated_cert turned off, and an
    admin-designated tsa_ca_refid resolving to a CA
    that exists, holds its cert and key, is not offline, is within its
    validity period and has a key that signs timestamps. Without this the
    protocol returns 503, so the dashboard must not report the CA path online.
    Only consumer is the dashboard, which wraps its own block.
    """
    from models import SystemConfig, CA
    if tsa_requires_dedicated_signer():
        return False
    row = SystemConfig.query.filter_by(key='tsa_ca_refid').first()
    refid = (row.value or '').strip() if row and row.value else ''
    if not refid:
        return False
    ca = CA.query.filter_by(refid=refid).first()
    if not (ca and ca.crt and ca.prv and not ca.offline and not ca.revoked_in_chain and not ca.cabf_mode):
        return False
    import base64
    try:
        cert = x509.load_pem_x509_certificate(base64.b64decode(ca.crt))
    except Exception:
        return False
    return (certificate_validity_problem(cert) is None
            and tsa_signer_key_problem(cert.public_key()) is None)
