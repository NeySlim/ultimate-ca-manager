"""The certificate decoder reads every certificate it is given (#480): the subject is the one that
issues none of the others, the rest follow its issuance path by name (a CA wins over a non-CA of the
same name), then whatever else was given, each entry shaped as the SSL checker's chain entries."""
import base64
import json
from datetime import datetime, timedelta, timezone

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import pkcs7, pkcs12
from cryptography.x509.oid import NameOID

from api.v2.tools.decoder import MAX_DECODE_CERTS
from tests.api_contract import assert_contract
from tests.ca_scope_support import world  # noqa: F401 (fixture)

URL = '/api/v2/tools/decode-cert'


def _name(cn):
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])


def _issue(cn, issuer=None, ca=False, issuer_name=None):
    """(certificate, key): self-signed without an issuer, else signed by issuer=(cert, key)."""
    key = ec.generate_private_key(ec.SECP256R1())
    now = datetime.now(timezone.utc)
    builder = (
        x509.CertificateBuilder()
        .subject_name(_name(cn))
        .issuer_name(issuer_name or (issuer[0].subject if issuer else _name(cn)))
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=90))
        .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True)
    )
    if not ca:
        builder = builder.add_extension(x509.SubjectAlternativeName([x509.DNSName(cn)]), critical=False)
    return builder.sign(issuer[1] if issuer else key, hashes.SHA256()), key


def _pem(cert):
    return cert.public_bytes(serialization.Encoding.PEM).decode()


@pytest.fixture(scope='module')
def pki():
    root = _issue('Decode Root', ca=True)
    inter = _issue('Decode Intermediate', issuer=root, ca=True)
    leaf = _issue('decode.test', issuer=inter)
    return {'root': root[0], 'inter': inter[0], 'leaf': leaf[0], 'leaf_key': leaf[1], 'inter_pair': inter}


def _decode(client, pem, status=200):
    r = client.post(URL, data=json.dumps({'pem': pem}), content_type='application/json')
    assert r.status_code == status, r.data
    return r.get_json()['data'] if status == 200 else r.get_json()


def _cns(entries):
    return [e['subject']['commonName'] for e in entries]


def test_a_fullchain_pem_is_read_whole_the_leaf_first(auth_client, pki):
    data = _decode(auth_client, ''.join(_pem(pki[k]) for k in ('leaf', 'inter', 'root')))
    assert data['subject']['commonName'] == 'decode.test'
    assert data['pem'] == _pem(pki['leaf'])
    assert data['certificate_count'] == 3
    assert data['input_format'] == 'pem'
    assert _cns(data['chain']) == ['Decode Intermediate', 'Decode Root']
    assert [c['pem'] for c in data['chain']] == [_pem(pki['inter']), _pem(pki['root'])]
    assert [c['on_path'] for c in data['chain']] == [True, True]
    assert [c['self_signed'] for c in data['chain']] == [False, True]
    assert [c['presented_index'] for c in data['chain']] == [1, 2]
    # The entries keep every field the chain had before (#480: no breaking change)
    assert {'extensions', 'public_key', 'version', 'signature_algorithm'} <= set(data['chain'][0])


def test_the_leaf_is_found_whatever_the_order(auth_client, pki):
    data = _decode(auth_client, ''.join(_pem(pki[k]) for k in ('root', 'leaf', 'inter')))
    assert data['subject']['commonName'] == 'decode.test'
    assert data['presented_index'] == 1
    assert _cns(data['chain']) == ['Decode Intermediate', 'Decode Root']
    assert [c['presented_index'] for c in data['chain']] == [2, 0]


def test_a_ca_wins_over_a_non_ca_of_the_issuers_name(auth_client, pki):
    # Same subject as the intermediate, no CA: it names the leaf's issuer but stays off the path
    lookalike = _issue('Decode Intermediate', issuer_name=pki['root'].subject)[0]
    pem = ''.join(_pem(c) for c in (pki['leaf'], lookalike, pki['inter'], pki['root']))
    data = _decode(auth_client, pem)
    assert data['subject']['commonName'] == 'decode.test'
    assert [(c['pem'], c['on_path']) for c in data['chain']] == [
        (_pem(pki['inter']), True), (_pem(pki['root']), True), (_pem(lookalike), False)]


def test_unrelated_certificates_keep_the_order_given(auth_client):
    first, second = _issue('First Alone')[0], _issue('Second Alone')[0]
    data = _decode(auth_client, _pem(first) + _pem(second))
    assert data['subject']['commonName'] == 'First Alone'
    assert [(c['subject']['commonName'], c['on_path']) for c in data['chain']] == [('Second Alone', False)]


def test_a_single_certificate_has_no_chain_and_its_pem(auth_client, pki):
    data = _decode(auth_client, _pem(pki['leaf']))
    assert 'chain' not in data
    assert data['pem'] == _pem(pki['leaf'])
    assert data['certificate_count'] == 1
    assert data['self_signed'] is False


def test_a_repeated_certificate_counts_once(auth_client, pki):
    data = _decode(auth_client, _pem(pki['leaf']) * 2 + _pem(pki['inter']))
    assert data['certificate_count'] == 2
    assert _cns(data['chain']) == ['Decode Intermediate']


def _many(count):
    root = _issue('Cap Root', ca=True)
    return [root[0]] + [_issue(f'cap{i}.test', issuer=root)[0] for i in range(count - 1)]


def test_the_decoder_reads_up_to_its_cap(auth_client):
    data = _decode(auth_client, ''.join(_pem(c) for c in _many(MAX_DECODE_CERTS)))
    assert data['certificate_count'] == MAX_DECODE_CERTS


def test_more_certificates_than_the_cap_are_refused(auth_client):
    body = _decode(auth_client, ''.join(_pem(c) for c in _many(MAX_DECODE_CERTS + 1)), status=400)
    assert f'at most {MAX_DECODE_CERTS} certificates' in json.dumps(body)


def test_a_pkcs7_bundle_follows_the_same_rule(auth_client, pki):
    bundle = pkcs7.serialize_certificates([pki['root'], pki['leaf'], pki['inter']], serialization.Encoding.PEM)
    data = _decode(auth_client, bundle.decode())
    assert data['subject']['commonName'] == 'decode.test'
    assert data['input_format'] == 'pkcs7'
    assert _cns(data['chain']) == ['Decode Intermediate', 'Decode Root']
    der = pkcs7.serialize_certificates([pki['inter'], pki['leaf']], serialization.Encoding.DER)
    data = _decode(auth_client, 'BASE64:' + base64.b64encode(der).decode())
    assert data['subject']['commonName'] == 'decode.test'
    assert data['input_format'] == 'pkcs7'


def test_a_pkcs12_gives_its_certificate_and_chain_never_its_key(auth_client, pki):
    p12 = pkcs12.serialize_key_and_certificates(
        b'decode', pki['leaf_key'], pki['leaf'], [pki['root'], pki['inter']], serialization.NoEncryption())
    data = _decode(auth_client, 'BASE64:' + base64.b64encode(p12).decode())
    assert data['subject']['commonName'] == 'decode.test'
    assert data['input_format'] == 'pkcs12'
    assert _cns(data['chain']) == ['Decode Intermediate', 'Decode Root']
    assert 'PRIVATE KEY' not in json.dumps(data)


def test_the_mocks_answer_of_a_decoded_fullchain_is_the_servers(auth_client, pki):
    assert_contract('tools_decode_cert_chain',
                    _decode(auth_client, ''.join(_pem(pki[k]) for k in ('leaf', 'inter', 'root'))))


def test_a_ca_certificate_completing_a_request_says_so_to_who_may_import_it(app, auth_client, world):  # noqa: F811
    """An intermediate requested here and signed outside takes the request's key on import: the
    decoder says so, to an account with write:cas only (others are not told a request exists)."""
    import uuid
    from models import Certificate, db
    from tests.test_import_review import _csr_b64, _enc
    root = _issue('Decode Pending Root', ca=True)
    inter, key = _issue('Decode Pending Intermediate', issuer=root, ca=True)
    assert _decode(auth_client, _pem(inter))['completes_pending_request'] is False
    with app.app_context():
        row = Certificate(refid=str(uuid.uuid4()), descr='Decode Pending Intermediate',
                          csr=_csr_b64('Decode Pending Intermediate', key, ca=True), prv=_enc(key),
                          crt=None, subject='CN=Decode Pending Intermediate')
        db.session.add(row)
        db.session.commit()
        row_id = row.id
    try:
        assert _decode(auth_client, _pem(inter))['completes_pending_request'] is True
        # A leaf never goes to the CAs; an account without write:cas is not told
        assert _decode(auth_client, _pem(_issue('decode-pending.test', issuer=root)[0]))['completes_pending_request'] is False
        reader = world.login(world.user(custom_role=world.role(permissions=['read:certificates', 'write:certificates'])))[0]
        assert _decode(reader, _pem(inter))['completes_pending_request'] is False
    finally:
        with app.app_context():
            db.session.delete(db.session.get(Certificate, row_id))
            db.session.commit()


def test_an_unreadable_block_is_named_and_the_others_decoded(auth_client, pki):
    """A fullchain whose last certificate is cut off: the readable ones are decoded, the broken
    block named by its position among the CERTIFICATE blocks (#480)."""
    broken = '-----BEGIN CERTIFICATE-----\nTUlJQm5vdCBhIGNlcnRpZmljYXRl\n-----END CERTIFICATE-----\n'
    data = _decode(auth_client, _pem(pki['leaf']) + _pem(pki['inter']) + broken)
    assert data['subject']['commonName'] == 'decode.test'
    assert data['certificate_count'] == 2
    assert data['unread_blocks'] == [3]
    # A block opened and never closed is named too; a readable input names none
    assert _decode(auth_client, _pem(pki['leaf']) + '-----BEGIN CERTIFICATE-----\nMIIB')['unread_blocks'] == [2]
    assert _decode(auth_client, _pem(pki['leaf']))['unread_blocks'] == []
    # Nothing readable at all: refused as before
    _decode(auth_client, broken, status=400)


_BEGIN = '-----BEGIN CERTIFICATE-----\n'
_END = '-----END CERTIFICATE-----\n'


def test_blocks_never_closed_stop_the_reading_at_the_first(auth_client, pki):
    """A paste of BEGIN lines alone: the first one never closed ends the reading, its position named."""
    leaf = _pem(pki['leaf'])
    spam = _BEGIN * ((250 * 1024 - len(leaf)) // len(_BEGIN))
    data = _decode(auth_client, leaf + spam)
    assert data['certificate_count'] == 1 and data['unread_blocks'] == [2]


@pytest.mark.parametrize('closed', [True, False])
def test_more_blocks_than_the_decoder_reads_are_refused(auth_client, pki, closed):
    """Unreadable blocks count toward the ceiling of certificates as readable ones do: a 400."""
    broken = _BEGIN + 'TUlJQm5vdA==\n' + (_END if closed else '')
    text = _pem(pki['leaf']) + broken * MAX_DECODE_CERTS + ('' if closed else _END)
    body = _decode(auth_client, text, status=400)
    assert 'Too many certificates' in json.dumps(body)


def _x509_label(pem):
    return pem.replace('BEGIN CERTIFICATE', 'BEGIN X509 CERTIFICATE').replace('END CERTIFICATE', 'END X509 CERTIFICATE')


def test_an_x509_certificate_block_is_read_beside_a_broken_one(auth_client, pki):
    """The label pyca also reads: such a block is decoded, never dropped without a word."""
    broken = _BEGIN + 'TUlJQm5vdA==\n' + _END
    data = _decode(auth_client, _pem(pki['leaf']) + _x509_label(_pem(pki['inter'])) + broken)
    assert data['certificate_count'] == 2 and data['unread_blocks'] == [3]
    assert _cns(data['chain']) == ['Decode Intermediate']
    alone = _decode(auth_client, _x509_label(_pem(pki['inter'])))
    assert alone['subject']['commonName'] == 'Decode Intermediate' and alone['input_format'] == 'pem'
    cut = _decode(auth_client, _x509_label(_pem(pki['leaf'])) + '-----BEGIN X509 CERTIFICATE-----\nMIIB')
    assert cut['certificate_count'] == 1 and cut['unread_blocks'] == [2]


def test_a_ca_already_registered_takes_no_request_key(app, auth_client):
    """Importing a CA that is already stored updates its record: the waiting request's key is not taken."""
    import uuid
    from models import CA, Certificate, db
    from services.import_service import extract_cert_info
    from tests.test_import_review import _csr_b64, _enc
    root = _issue('Decode Known Root', ca=True)
    inter, key = _issue('Decode Known Intermediate', issuer=root, ca=True)
    with app.app_context():
        request_row = Certificate(refid=str(uuid.uuid4()), descr='Decode Known Intermediate',
                                  csr=_csr_b64('Decode Known Intermediate', key, ca=True), prv=_enc(key),
                                  crt=None, subject='CN=Decode Known Intermediate')
        info = extract_cert_info(inter)
        ca_row = CA(refid=str(uuid.uuid4()), descr='Decode Known Intermediate', serial=0,
                    crt=base64.b64encode(_pem(inter).encode()).decode(), subject=info['subject'],
                    issuer=info['issuer'], serial_number=str(inter.serial_number))
        db.session.add_all([request_row, ca_row])
        db.session.commit()
        ids = request_row.id, ca_row.id
    try:
        assert _decode(auth_client, _pem(inter))['completes_pending_request'] is False
    finally:
        with app.app_context():
            db.session.delete(db.session.get(Certificate, ids[0]))
            db.session.delete(db.session.get(CA, ids[1]))
            db.session.commit()


def test_copies_of_one_certificate_count_toward_the_cap(auth_client, pki):
    """More blocks than the decoder reads answer 400 even when every block reads and they are all one certificate."""
    body = _decode(auth_client, _pem(pki['leaf']) * (MAX_DECODE_CERTS + 1), status=400)
    assert 'Too many certificates' in json.dumps(body)
    assert _decode(auth_client, _pem(pki['leaf']) * MAX_DECODE_CERTS)['certificate_count'] == 1


def test_a_cut_block_does_not_hide_a_closed_block_of_the_other_label(auth_client, pki):
    """A CERTIFICATE block never closed, then a closed X509 CERTIFICATE block: the latter is read, the former named."""
    data = _decode(auth_client, _pem(pki['leaf']) + _BEGIN + 'MIIB\n' + _x509_label(_pem(pki['inter'])))
    assert data['certificate_count'] == 2 and data['unread_blocks'] == [2]
    assert _cns(data['chain']) == ['Decode Intermediate']


def test_a_failing_pending_lookup_never_fails_the_decode(app, auth_client, pki, monkeypatch):
    """The waiting request is a hint: a lookup that raises answers false, the decode still answers 200."""
    import services.import_service as imports

    def boom(*_args, **_kwargs):
        raise RuntimeError('lookup failed')
    monkeypatch.setattr(imports, 'find_existing_ca', lambda *a, **k: None)
    monkeypatch.setattr(imports, 'find_pending_csr_for_certificate', boom)
    data = _decode(auth_client, _pem(pki['inter']))
    assert data['completes_pending_request'] is False
