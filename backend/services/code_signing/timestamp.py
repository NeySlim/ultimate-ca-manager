"""RFC 3161 timestamp of a code signature, asked of UCM's own TSA without leaving the process."""
import hashlib
import logging
import secrets
from datetime import datetime
from typing import NamedTuple

from asn1crypto import tsp

from models import SystemConfig
from services.code_signing.errors import TimestampFailed
from services.tsa_service import TSAConfigurationError, TSAService, load_configured_signer, tsa_is_enabled
from utils import key_algorithms

logger = logging.getLogger(__name__)


class Timestamp(NamedTuple):
    token: bytes
    serial: int
    time: datetime


def timestamp_authority() -> TSAService:
    """The TSA of UCM, or TimestampFailed. Only a dedicated signer will do (RFC 3161 §2.3)."""
    if not tsa_is_enabled():
        raise TimestampFailed('disabled', 'The timestamp service is disabled')
    try:
        configured = load_configured_signer()
        if configured is None:
            raise TimestampFailed('not_configured', 'The timestamp service has no dedicated signing certificate')
        cert, key, chain = configured
        if key_algorithms.post_quantum_info(cert.public_key_algorithm_oid) is not None:
            # Not proven on the Windows versions in service
            raise TimestampFailed('algorithm', 'The timestamp service signs with a post-quantum key, which '
                                               'Authenticode does not take: give it an RSA or ECDSA certificate')
        policy = SystemConfig.query.filter_by(key='tsa_policy_oid').first()
        return TSAService(cert, key, policy.value if policy and policy.value else '1.2.3.4.1', chain_certs=chain)
    except TSAConfigurationError as exc:
        logger.error('Code signature refused, TSA signer unusable: %s', exc)
        raise TimestampFailed(exc.reason, 'The signing certificate of the timestamp service cannot be used') from None


def timestamp_signature(authority: TSAService, signature: bytes, algorithm: str) -> Timestamp:
    """The token over the digest of *signature* (RFC 3161 appendix A), checked as §2.4.2 asks a client to."""
    imprint, nonce = hashlib.new(algorithm, signature).digest(), secrets.randbits(63)
    request = tsp.TimeStampReq({
        'version': 1, 'cert_req': True, 'nonce': nonce,
        'message_imprint': {'hash_algorithm': {'algorithm': algorithm}, 'hashed_message': imprint},
    }).dump()
    try:
        response, _status = authority.process_request(request)
        if authority.issued_token_metadata(response) is None:
            raise ValueError('no token granted')
        token = tsp.TimeStampResp.load(response)['time_stamp_token']
        info = token['content']['encap_content_info']['content'].parsed
        if info['message_imprint']['hashed_message'].native != imprint or info['nonce'].native != nonce:
            raise ValueError('the token answers another request')
        return Timestamp(token.dump(), info['serial_number'].native, info['gen_time'].native)
    except Exception as exc:
        logger.error('Code signature discarded, no timestamp: %s', type(exc).__name__)
        raise TimestampFailed('failed', 'The timestamp service did not issue a timestamp') from None
