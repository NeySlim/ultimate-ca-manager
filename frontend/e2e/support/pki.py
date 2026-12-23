"""Test material the end-to-end suite cannot make with node:crypto: certificates signed outside
UCM, their PKCS#12, CSRs and SCEP PKCSReq messages. One JSON object on stdout per call.

    pki.py leaf <cn> <password>         a leaf of a throwaway root: cert_pem, key_pem, p12 (base64)
    pki.py csr <cn>                     an EC P-256 CSR naming <cn> in its CN and SAN: csr_der (base64)
    pki.py scep <ca_pem_file> <cn> [challenge]
                                        a PKCSReq to the CA (RFC 8894 §3.3.1), its CSR carrying the
                                        challengePassword when given: message (base64), transaction_id
    pki.py p521root <cn>                a P-521 root signed with SHA-512, no SKI nor AKI: cert_pem, key_pem (SEC1)
    pki.py fullchain <cn>               <cn> under an intermediate and a root made here: leaf_pem, inter_pem, root_pem
"""
import base64
import datetime
import hashlib
import json
import os
import sys

from asn1crypto import cms, core, x509 as ax509
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
from cryptography.hazmat.primitives.serialization import pkcs7, pkcs12
from cryptography.x509.oid import AttributeOID, NameOID

NOW = datetime.datetime.now(datetime.timezone.utc)


def b64(data):
    return base64.b64encode(data).decode()


def name(cn):
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])


def self_signed(key, cn, ca=False):
    builder = (x509.CertificateBuilder().subject_name(name(cn)).issuer_name(name(cn)).public_key(key.public_key())
               .serial_number(x509.random_serial_number())
               .not_valid_before(NOW - datetime.timedelta(minutes=5)).not_valid_after(NOW + datetime.timedelta(days=30)))
    if ca:
        builder = builder.add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
    return builder.sign(key, hashes.SHA256())


def leaf(cn, password):
    root_key = ec.generate_private_key(ec.SECP256R1())
    root = self_signed(root_key, f'{cn} external root', ca=True)
    key = ec.generate_private_key(ec.SECP256R1())
    cert = (x509.CertificateBuilder().subject_name(name(cn)).issuer_name(root.subject).public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(NOW - datetime.timedelta(minutes=5)).not_valid_after(NOW + datetime.timedelta(days=30))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(cn)]), critical=False)
            .sign(root_key, hashes.SHA256()))
    p12 = pkcs12.serialize_key_and_certificates(
        cn.encode(), key, cert, None, serialization.BestAvailableEncryption(password.encode()))
    return {'cert_pem': cert.public_bytes(serialization.Encoding.PEM).decode(), 'p12': b64(p12),
            'key_pem': key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                         serialization.NoEncryption()).decode(),
            'serial_number': str(cert.serial_number)}


def csr(cn):
    key = ec.generate_private_key(ec.SECP256R1())
    req = (x509.CertificateSigningRequestBuilder().subject_name(name(cn))
           .add_extension(x509.SubjectAlternativeName([x509.DNSName(cn)]), critical=False)
           .sign(key, hashes.SHA256()))
    return {'csr_der': b64(req.public_bytes(serialization.Encoding.DER))}


SCEP_MESSAGE_TYPE = '2.16.840.1.113733.1.9.2'
SCEP_SENDER_NONCE = '2.16.840.1.113733.1.9.5'
SCEP_TRANSACTION_ID = '2.16.840.1.113733.1.9.7'


def scep(ca_pem_file, cn, challenge=None):
    with open(ca_pem_file, 'rb') as f:
        ca = x509.load_pem_x509_certificate(f.read())
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    signer = self_signed(key, cn)
    builder = x509.CertificateSigningRequestBuilder().subject_name(name(cn))
    if challenge:
        # PKCS#9 challengePassword (1.2.840.113549.1.9.7), the secret the profile checks
        builder = builder.add_attribute(AttributeOID.CHALLENGE_PASSWORD, challenge.encode())
    request = builder.sign(key, hashes.SHA256())
    # messageData: the CSR enveloped for the CA's RSA key (AES-128-CBC, the RFC's default)
    enveloped = (pkcs7.PKCS7EnvelopeBuilder().set_data(request.public_bytes(serialization.Encoding.DER))
                 .add_recipient(ca).encrypt(serialization.Encoding.DER, [pkcs7.PKCS7Options.Binary]))
    transaction_id = hashlib.sha256(key.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)).hexdigest()
    signed_attrs = cms.CMSAttributes([
        {'type': 'content_type', 'values': ['data']},
        {'type': 'message_digest', 'values': [hashlib.sha256(enveloped).digest()]},
        {'type': 'signing_time', 'values': [cms.Time({'utc_time': core.UTCTime(NOW)})]},
        {'type': SCEP_MESSAGE_TYPE, 'values': [core.PrintableString('19')]},
        {'type': SCEP_TRANSACTION_ID, 'values': [core.PrintableString(transaction_id)]},
        {'type': SCEP_SENDER_NONCE, 'values': [core.OctetString(os.urandom(16))]},
    ])
    signature = key.sign(signed_attrs.dump(), padding.PKCS1v15(), hashes.SHA256())
    signer_asn1 = ax509.Certificate.load(signer.public_bytes(serialization.Encoding.DER))
    signed = cms.SignedData({
        'version': 'v1',
        'digest_algorithms': [{'algorithm': 'sha256'}],
        'encap_content_info': {'content_type': 'data', 'content': enveloped},
        'certificates': [signer_asn1],
        'signer_infos': [{
            'version': 'v1',
            'sid': cms.SignerIdentifier({'issuer_and_serial_number': {
                'issuer': signer_asn1.issuer, 'serial_number': signer_asn1.serial_number}}),
            'digest_algorithm': {'algorithm': 'sha256'},
            'signed_attrs': signed_attrs,
            'signature_algorithm': {'algorithm': 'rsassa_pkcs1v15'},
            'signature': signature,
        }],
    })
    message = cms.ContentInfo({'content_type': 'signed_data', 'content': signed}).dump()
    return {'message': b64(message), 'transaction_id': transaction_id}


def p521root(cn):
    key = ec.generate_private_key(ec.SECP521R1())
    cert = (x509.CertificateBuilder().subject_name(name(cn)).issuer_name(name(cn)).public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(NOW - datetime.timedelta(minutes=5)).not_valid_after(NOW + datetime.timedelta(days=3650))
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .add_extension(x509.KeyUsage(False, False, False, False, False, True, True, False, False), critical=True)
            .sign(key, hashes.SHA512()))
    key_pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
                                serialization.NoEncryption())
    return {'cert_pem': cert.public_bytes(serialization.Encoding.PEM).decode(), 'key_pem': key_pem.decode()}


def fullchain(cn):
    root_key = ec.generate_private_key(ec.SECP256R1())
    root = self_signed(root_key, f'{cn} root', ca=True)
    inter_key = ec.generate_private_key(ec.SECP256R1())
    inter = (x509.CertificateBuilder().subject_name(name(f'{cn} intermediate')).issuer_name(root.subject)
             .public_key(inter_key.public_key()).serial_number(x509.random_serial_number())
             .not_valid_before(NOW - datetime.timedelta(minutes=5)).not_valid_after(NOW + datetime.timedelta(days=30))
             .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
             .sign(root_key, hashes.SHA256()))
    key = ec.generate_private_key(ec.SECP256R1())
    cert = (x509.CertificateBuilder().subject_name(name(cn)).issuer_name(inter.subject).public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(NOW - datetime.timedelta(minutes=5)).not_valid_after(NOW + datetime.timedelta(days=30))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(cn)]), critical=False)
            .sign(inter_key, hashes.SHA256()))
    pem = lambda c: c.public_bytes(serialization.Encoding.PEM).decode()
    return {'leaf_pem': pem(cert), 'inter_pem': pem(inter), 'root_pem': pem(root)}


if __name__ == '__main__':
    command, *args = sys.argv[1:]
    print(json.dumps({'leaf': leaf, 'csr': csr, 'scep': scep, 'p521root': p521root, 'fullchain': fullchain}[command](*args)))
