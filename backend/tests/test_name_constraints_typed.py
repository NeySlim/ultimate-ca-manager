"""#474: the name constraints of a certificate's details, typed as a CA's creation takes them."""
import datetime
import ipaddress

from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from utils.cert_extensions import parse_certificate_extensions


def _ca_with(constraints):
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'Typed NC CA')])
    now = datetime.datetime.now(datetime.timezone.utc)
    return (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now)
            .not_valid_after(now + datetime.timedelta(days=1))
            .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
            .add_extension(constraints, critical=True)
            .sign(key, hashes.SHA256()))


def test_subtrees_are_typed():
    nc = x509.NameConstraints(
        permitted_subtrees=[x509.DNSName('example.test'), x509.RFC822Name('.example.test'),
                            x509.UniformResourceIdentifier('.example.test')],
        excluded_subtrees=[x509.IPAddress(ipaddress.ip_network('10.0.0.0/8')),
                           x509.DirectoryName(x509.Name([x509.NameAttribute(NameOID.ORGANIZATION_NAME, 'Other')]))],
    )
    ext = parse_certificate_extensions(_ca_with(nc))['name_constraints']
    assert ext['permitted_names'] == [
        {'type': 'dns', 'value': 'example.test'}, {'type': 'email', 'value': '.example.test'},
        {'type': 'uri', 'value': '.example.test'}]
    assert ext['excluded_names'] == [{'type': 'ip', 'value': '10.0.0.0/8'}, {'type': 'dirName', 'value': 'O=Other'}]
    # The untyped lists the details show are unchanged
    assert ext['permitted'] == ['example.test', '.example.test', '.example.test']


def test_one_side_only():
    nc = x509.NameConstraints(permitted_subtrees=[x509.DNSName('example.test')], excluded_subtrees=None)
    ext = parse_certificate_extensions(_ca_with(nc))['name_constraints']
    assert ext['permitted_names'] == [{'type': 'dns', 'value': 'example.test'}]
    assert 'excluded_names' not in ext
