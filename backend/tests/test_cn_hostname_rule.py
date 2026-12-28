"""Which CN is a hostname, decided once and honestly (DUP-PKI-012).

Five rules judged a Common Name, and one of them was documented as something
it was not: ``utils.san_parse.cn_looks_like_hostname`` promised
"FQDN / wildcard hostname" and its body was ``'.' in value``. It is the rule
that decides whether the CN is copied into a DNS SAN, so a display-name CN
became a dNSName:

* ``CN=Example, Inc.`` was issued carrying ``DNS:Example, Inc.`` — a 201 and a
  certificate no relying party can match on that name;
* ``CN=café.example.com`` answered 500, because ``x509.DNSName`` refuses a
  U-label and nothing converted it.

The syntactic rule wins, because this decision *grants* an identity. The
neighbouring rule in ``services/trust_store/constraints_mixin`` was left
alone on purpose: it decides whether a CN carries a DNS identity to *check*
against a name constraint, and it must stay the more inclusive of the two.
"""
import pytest

from utils.san_parse import auto_san_buckets_from_cn, cn_looks_like_hostname

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')


@pytest.mark.parametrize('cn,is_hostname', [
    # Display names: a dot does not make a hostname.
    ('Example, Inc.', False),
    ('Acme S.A.', False),
    ('John Doe v2.0', False),
    ('John Doe', False),
    # Not ASCII: x509.DNSName refuses it, so it is not a name UCM can emit.
    ('café.example.com', False),
    # The wildcard short-circuit used to accept this outright.
    ('*. ', False),
    ('*.', False),
    # Real hostnames; no underscore in a dNSName (RFC 5280 §4.2.1.6).
    ('web.example.com', True),
    ('*.example.com', True),
    ('host_name.example.com', False),
    ('_sip._tcp.example.com', False),
    ('srv-1.corp.example', True),
    ('3.5', True),
    ('example.com.', True),
    # Still not hostnames.
    ('localhost', False),
    ('user@example.com', False),
    ('10.0.0.1', False),
    ('-bad.example.com', False),
    ('a' * 64 + '.example.com', False),
    ('', False),
])
def test_cn_looks_like_hostname_matches_its_docstring(cn, is_hostname):
    assert cn_looks_like_hostname(cn) is is_hostname


@pytest.mark.parametrize('cn,expected_dns', [
    ('Example, Inc.', []),
    ('café.example.com', []),
    ('web.example.com', ['web.example.com']),
])
def test_only_a_hostname_cn_becomes_a_dns_san(cn, expected_dns):
    assert auto_san_buckets_from_cn(cn, 'server')['san_dns'] == expected_dns


def test_a_display_name_cn_is_issued_without_a_bogus_dns_san(auth_client, create_ca):
    ca = create_ca(cn='CN rule CA')
    response = auth_client.post('/api/v2/certificates', json={
        'cn': 'Example, Inc.', 'ca_id': ca['id'],
        'cert_type': 'server', 'validity_days': 30,
    })
    assert response.status_code == 201
    assert response.get_json()['data']['san_dns'] in ([], '[]', None)


def test_a_non_ascii_cn_no_longer_answers_500(auth_client, create_ca):
    """It reached x509.DNSName and raised there."""
    ca = create_ca(cn='CN rule CA idn')
    response = auth_client.post('/api/v2/certificates', json={
        'cn': 'café.example.com', 'ca_id': ca['id'],
        'cert_type': 'server', 'validity_days': 30,
    })
    assert response.status_code == 201


def test_the_name_constraints_rule_stays_the_inclusive_one():
    """It answers a different question and must not delegate here."""
    from services.trust_store.constraints_mixin import _DNS_LIKE_CN

    # An IP-shaped CN is a DNS identity for the constraint check, and is not a
    # hostname for the SAN-granting rule.
    assert bool(_DNS_LIKE_CN.match('10.0.0.1')) is True
    assert cn_looks_like_hostname('10.0.0.1') is False


# --- a CN of one label (nas): clients match a server by its SAN only (RFC 9110 4.3.4, RFC 9525 6.3)

@pytest.mark.parametrize('cn,cert_type,dns', [
    ('nas', 'server', ['nas']), ('NAS-01.', 'server', ['NAS-01']), ('nas', 'combined', ['nas']),
    ('nas', 'client', []), ('nas', 'email', []), ('nas', 'code_signing', []),
    ('John Doe', 'server', []), ('my_host', 'server', []), ('1234', 'server', []), ('café', 'server', []), ('*', 'server', []),
])
def test_a_one_label_cn_names_a_server_only_without_san(cn, cert_type, dns):
    assert auto_san_buckets_from_cn(cn, cert_type, sans_given=False)['san_dns'] == dns
    assert auto_san_buckets_from_cn(cn, cert_type, sans_given=True)['san_dns'] == []


@pytest.mark.parametrize('more,names', [
    ({}, ['nas']), ({'email': 'ops@example.com'}, ['nas']), ({'san_ip': ['192.0.2.7']}, []),
    ({'san_dns': ['nas.example.com']}, ['nas.example.com']), ({'san': ['uri:https://nas.example.com']}, []), ({'cert_type': 'client'}, []),
])
def test_the_certificate_carries_the_name_of_its_server(auth_client, create_ca, more, names):
    from cryptography import x509
    ca = create_ca(cn='CN rule CA one label')
    r = auth_client.post('/api/v2/certificates', json={
        'cn': 'nas', 'ca_id': ca['id'], 'cert_type': 'server', 'validity_days': 30, **more})
    assert r.status_code == 201, r.data
    row = r.get_json()['data']
    pem = auth_client.get(f"/api/v2/certificates/{row['id']}").get_json()['data']['pem']
    try:
        found = x509.load_pem_x509_certificate(pem.encode()).extensions.get_extension_for_class(
            x509.SubjectAlternativeName).value.get_values_for_type(x509.DNSName)
    except x509.ExtensionNotFound:
        found = []
    assert found == names


def test_the_name_constraints_of_the_ca_judge_it(auth_client, create_ca):
    """The name it now carries is held to them, like any other."""
    ca = create_ca(cn='CN rule CA constrained')
    sub = auth_client.post('/api/v2/cas', json={
        'commonName': 'CN rule constrained sub', 'type': 'intermediate', 'parentCAId': ca['id'], 'keyAlgo': 'EC', 'keySize': 'P-256',
        'validityYears': 2, 'nameConstraints': {'permitted_dns': ['example.com']}})
    assert sub.status_code == 201, sub.data
    r = auth_client.post('/api/v2/certificates', json={
        'cn': 'nas', 'ca_id': sub.get_json()['data']['id'], 'cert_type': 'server', 'validity_days': 30})
    assert r.status_code == 400 and 'nas' in r.get_json()['message']
