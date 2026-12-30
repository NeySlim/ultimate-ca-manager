"""The certificates a TLS peer sent, read from the handshake already made."""
import ssl


def sent_certificates(ssock):
    """DER certificates the peer sent. SSLSocket.get_unverified_chain is Python 3.13+; on 3.10-3.12
    the private SSL object has it (Certificate objects); without either, the leaf stands alone."""
    public = getattr(ssock, 'get_unverified_chain', None)
    if public is not None:
        return public() or []
    private = getattr(getattr(ssock, '_sslobj', None), 'get_unverified_chain', None)
    if private is None:
        return []
    return [c.public_bytes(ssl._ssl.ENCODING_DER) for c in (private() or [])]
