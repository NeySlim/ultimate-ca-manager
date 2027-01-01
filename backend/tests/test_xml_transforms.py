"""A signed message chooses the XML transforms its reader runs, before the reader knows who signed: only
canonicalisations are run, a few of them, on a document that is cheap to canonicalise."""
import base64
import time

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from lxml import etree

from api.v2.sso import saml_sp
from services.wstep.soap_envelope import SOAP_NS, WSSE_NS, WSU_NS
from services.wstep.ws_security import WSSecurityError, verify_signed_request
from tests.test_saml_strict_validation import (  # noqa: F401
    REFUSED, _module_provider, _post, _response, idp_signer, provider)
from tests.test_wstep_xmldsig_algorithms import C, _self_signed, _signed_security_header

DS = 'http://www.w3.org/2000/09/xmldsig#'
EXCLUSIVE = 'http://www.w3.org/2001/10/xml-exc-c14n#'
XPATH = 'http://www.w3.org/TR/1999/REC-xpath-19991116'
# Evaluated on each node, for each node, for each node: a second for 200 of them, minutes for 2000
CUBIC = f'<ds:Transform Algorithm="{XPATH}"><ds:XPath>count(//a[count(//a)=1])=1</ds:XPath></ds:Transform>'
MANY = '<a/>' * 600
SECONDS = 2  # a fraction of it here, ten times as much without the refusal


def _transform(algorithm=EXCLUSIVE):
    return f'<ds:Transform Algorithm="{algorithm}"/>'


def _reference(uri, transforms):
    return (f'<ds:Reference URI="{uri}"><ds:Transforms>{transforms}</ds:Transforms>'
            '<ds:DigestMethod Algorithm="http://www.w3.org/2001/04/xmlenc#sha256"/>'
            '<ds:DigestValue>AAAA</ds:DigestValue></ds:Reference>')


def _signature(references, more=''):
    return (f'<ds:Signature xmlns:ds="{DS}"><ds:SignedInfo><ds:CanonicalizationMethod Algorithm="{EXCLUSIVE}"/>'
            f'<ds:SignatureMethod Algorithm="http://www.w3.org/2001/04/xmldsig-more#rsa-sha256"/>{references}'
            f'</ds:SignedInfo><ds:SignatureValue>AAAA</ds:SignatureValue>{more}</ds:Signature>')


@pytest.fixture(scope='module')
def signer():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return key, _self_signed(key)


def _header(signer, signature, body):
    token = base64.b64encode(signer[1].public_bytes(serialization.Encoding.DER)).decode()
    return etree.fromstring(
        f'<s:Envelope xmlns:s="{SOAP_NS}" xmlns:w="{WSSE_NS}" xmlns:u="{WSU_NS}"><s:Header><w:Security>'
        f'<w:BinarySecurityToken>{token}</w:BinarySecurityToken>{signature}</w:Security></s:Header>'
        f'<s:Body u:Id="body-1">{body}</s:Body></s:Envelope>').find(f'.//{{{WSSE_NS}}}Security')


ATTRIBUTES = '<b ' + ' '.join(f'a{i}="1"' for i in range(300)) + '/>'


@pytest.mark.parametrize('signature,body,said', [
    (_signature(_reference('#body-1', CUBIC)), MANY, 'not allowed'),
    (_signature(_reference('#body-1', _transform('http://www.w3.org/TR/1999/REC-xslt-19991116'))), '', 'not allowed'),
    (_signature(_reference('#body-1', _transform()), '<ds:Object><ds:Manifest>' + _reference('', CUBIC)
                + '</ds:Manifest></ds:Object>'), MANY, 'not allowed'),
    (_signature(_reference('#body-1', _transform() * 17)), '', 'Too many XML transforms'),
    (_signature(_reference('#body-1', '') * 17), '', 'Too many XML transforms'),
    (_signature(_reference('#body-1', _transform())), ATTRIBUTES, 'attributes'),
], ids=['XPath', 'XSLT', 'manifest', 'transforms', 'references', 'attributes'])
def test_a_wstep_signature_runs_no_costly_transform(signer, signature, body, said):
    started = time.monotonic()
    with pytest.raises(WSSecurityError, match=said):
        verify_signed_request(_header(signer, signature, body))
    assert time.monotonic() - started < SECONDS


def test_an_ordinary_wstep_signature_still_verifies(signer):
    cert_der, _ = verify_signed_request(_signed_security_header(signer, C.TransformRsaSha256, C.TransformSha256))
    assert cert_der == signer[1].public_bytes(serialization.Encoding.DER)


def test_a_wstep_signer_with_a_large_exponent_is_refused():
    from tests.test_hostile_encodings import _numbers_of_a_large_exponent
    key = _numbers_of_a_large_exponent().private_key()
    with pytest.raises(WSSecurityError, match='exponent'):
        verify_signed_request(_signed_security_header((key, _self_signed(key)), C.TransformRsaSha256, C.TransformSha256))


# ---- SAML ------------------------------------------------------------------------------------

def _with_signature(saml_response, transforms, body=''):
    """An ordinary response whose own signature is replaced: nobody needs the key of the identity provider."""
    root = etree.fromstring(base64.b64decode(saml_response))
    [old] = root.findall(f'.//{{{DS}}}Signature')
    signed = old.getparent().get('ID')
    new = etree.fromstring(_signature(_reference(f'#{signed}', transforms), f'<ds:Object>{body}</ds:Object>'))
    old.getparent().replace(old, new)
    return base64.b64encode(etree.tostring(root)).decode()


@pytest.mark.parametrize('transforms,body,said', [
    (CUBIC, MANY, 'not allowed'), (_transform() * 5, '', 'Too many XML transforms'), (_transform(), ATTRIBUTES, 'attributes'),
], ids=['XPath', 'transforms', 'attributes'])
def test_a_saml_response_runs_no_costly_transform(app, provider, idp_signer, caplog, transforms, body, said):  # noqa: F811
    sent = _with_signature(_response(idp_signer), transforms, body)
    started = time.monotonic()
    location = _post(app.test_client(), sent)
    assert location.endswith(REFUSED) and time.monotonic() - started < SECONDS
    assert said in caplog.text


def test_a_saml_response_of_more_than_a_megabyte_is_not_read(app, provider, idp_signer, monkeypatch, caplog):  # noqa: F811
    from api.v2.sso import login_routes
    monkeypatch.setattr(login_routes, '_get_saml_auth', lambda *a, **k: pytest.fail('read'))
    location = _post(app.test_client(), _response(idp_signer) + ' ' * saml_sp.MAX_RESPONSE)
    assert location.endswith(REFUSED) and '1024 KB' in caplog.text


@pytest.mark.parametrize('keys,transforms,said', [
    (17, '', 'Too many encrypted keys'), (1, CUBIC, 'not allowed')], ids=['keys', 'XPath'])
def test_an_encrypted_assertion_is_checked_before_it_is_opened(signer, keys, transforms, said):
    from onelogin.saml2.utils import OneLogin_Saml2_Utils
    key = signer[0].private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                  serialization.NoEncryption())
    sealed = ('<x:EncryptedKey><x:EncryptionMethod Algorithm="http://www.w3.org/2001/04/xmlenc#rsa-oaep-mgf1p"/>'
              f'<x:CipherData><x:CipherValue>{"A" * 344}</x:CipherValue></x:CipherData></x:EncryptedKey>')
    root = etree.fromstring(
        '<r><x:EncryptedData xmlns:x="http://www.w3.org/2001/04/xmlenc#" xmlns:ds="http://www.w3.org/2000/09/xmldsig#">'
        '<x:EncryptionMethod Algorithm="http://www.w3.org/2001/04/xmlenc#aes256-cbc"/>'
        f'<ds:KeyInfo>{sealed * keys}</ds:KeyInfo><x:CipherData><x:CipherReference URI=""><x:Transforms>{transforms}'
        '</x:Transforms></x:CipherReference></x:CipherData></x:EncryptedData></r>')
    with pytest.raises(ValueError, match=said):
        OneLogin_Saml2_Utils.decrypt_element(root[0], key, inplace=True)
