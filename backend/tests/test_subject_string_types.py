"""Subject attributes whose ASN.1 string type cannot hold the value are refused:
emailAddress and domainComponent are IA5String (RFC 2985 §5.2.1, RFC 4519 §2.4),
serialNumber a PrintableString (RFC 5280 annex A); strict readers refuse the rest."""
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.name import _ASN1Type
from cryptography.x509.oid import NameOID

from models import db
from services.trust_store import TrustStoreService
from utils.request_names import RequestRejected, refuse_malformed_request, subject_encoding_error

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates', 'drop_new_users')

EMAIL_MSG = ('The subject e-mail address must be ASCII (IA5String); '
             'internationalized addresses (RFC 9598) are not supported')
A_LABEL = 'write the domain in its A-label form (xn--)'


def _name(*attrs):
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'subject.example.test'), *attrs])


class TestSubjectEncodingError:
    def test_ascii_values_pass(self):
        assert subject_encoding_error(_name(
            x509.NameAttribute(NameOID.EMAIL_ADDRESS, 'a@example.com'),
            x509.NameAttribute(NameOID.DOMAIN_COMPONENT, 'example'),
            x509.NameAttribute(NameOID.SERIAL_NUMBER, 'AB-12 (x)'))) is None

    def test_a_non_ascii_local_part_is_refused_without_the_a_label_hint(self):
        err = subject_encoding_error(_name(x509.NameAttribute(NameOID.EMAIL_ADDRESS, 'rené@example.com')))
        assert err == EMAIL_MSG

    def test_a_non_ascii_domain_alone_gets_the_a_label_hint(self):
        err = subject_encoding_error(_name(x509.NameAttribute(NameOID.EMAIL_ADDRESS, 'rene@exämple.com')))
        assert err == f'{EMAIL_MSG}; {A_LABEL}'

    def test_an_email_tagged_utf8_is_refused_too(self):
        err = subject_encoding_error(_name(x509.NameAttribute(
            NameOID.EMAIL_ADDRESS, 'rené@example.com', _ASN1Type.UTF8String)))
        assert err == EMAIL_MSG

    def test_a_non_ascii_domain_component_is_refused(self):
        err = subject_encoding_error(_name(x509.NameAttribute(NameOID.DOMAIN_COMPONENT, 'exämple')))
        assert err.startswith('The subject domainComponent must be ASCII (IA5String)')
        assert 'A-label form (xn--)' in err

    @pytest.mark.parametrize('value', ['é1', 'a@1', 'x*y'])
    def test_a_serial_number_off_the_printable_alphabet_is_refused(self, value):
        err = subject_encoding_error(_name(x509.NameAttribute(NameOID.SERIAL_NUMBER, value)))
        assert err and err.startswith('The subject serialNumber must use the PrintableString alphabet')


class TestBuildSubject:
    def test_build_subject_refuses_a_non_ascii_email(self):
        with pytest.raises(RequestRejected, match=r'must be ASCII \(IA5String\)'):
            TrustStoreService.build_subject({'CN': 'a.example', 'email': 'rené@example.com'})

    def test_an_ascii_email_still_builds(self):
        name = TrustStoreService.build_subject({'CN': 'a.example', 'email': 'rene@example.com'})
        assert name.get_attributes_for_oid(NameOID.EMAIL_ADDRESS)[0].value == 'rene@example.com'


class TestCsrPath:
    """The CSR trunk checks the alphabet even where it skips the bounds."""

    def test_the_renewed_subject_is_checked(self):
        subject = _name(x509.NameAttribute(NameOID.EMAIL_ADDRESS, 'rené@example.com'))

        class Renewed:
            pass
        renewed = Renewed()
        renewed.subject = subject
        renewed.extensions = x509.Extensions([])
        with pytest.raises(RequestRejected, match=r'IA5String'):
            refuse_malformed_request(subject, [], renewed)

    def test_an_override_subject_is_checked(self, app):
        from tests.test_cert_profile_names import _cn, _csr
        key = ec.generate_private_key(ec.SECP256R1())
        ca_name = x509.Name(_cn('IA5 override CA'))
        from datetime import datetime, timedelta, timezone
        now = datetime.now(timezone.utc)
        ca_cert = (x509.CertificateBuilder().subject_name(ca_name).issuer_name(ca_name)
                   .public_key(key.public_key()).serial_number(x509.random_serial_number())
                   .not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=365))
                   .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
                   .sign(key, hashes.SHA256()))
        override = x509.Name(_cn('ad.example.test') + [
            x509.NameAttribute(NameOID.DOMAIN_COMPONENT, 'exämple')])
        with app.app_context():
            with pytest.raises(RequestRejected, match='domainComponent'):
                TrustStoreService.sign_csr(
                    csr_pem=_csr(_cn('ad.example.test')).public_bytes(serialization.Encoding.PEM),
                    ca_cert=ca_cert, ca_private_key=key, validity_days=30, cert_type='server_cert',
                    override_subject=override)

    @pytest.mark.parametrize('attr,needle', [
        (x509.NameAttribute(NameOID.EMAIL_ADDRESS, 'rené@example.com'), 'e-mail address'),
        (x509.NameAttribute(NameOID.DOMAIN_COMPONENT, 'exämple'), 'domainComponent'),
        (x509.NameAttribute(NameOID.SERIAL_NUMBER, 'é1', _ASN1Type.UTF8String), 'serialNumber'),
    ])
    def test_sign_csr_refuses_with_400(self, auth_client, create_ca, attr, needle):
        from tests.test_cert_profile_names import _cn, _csr, _sign, _upload
        ca = create_ca(cn=f'IA5 sign CSR CA {needle}')
        csr_id = _upload(auth_client, _csr(_cn('ia5.example.test') + [attr]))
        r = _sign(auth_client, csr_id, ca['id'])
        assert r.status_code == 400, r.get_json()
        assert needle in r.get_json()['message']


class TestIssueForm:
    def test_a_non_ascii_email_is_refused(self, auth_client, create_ca):
        ca = create_ca(cn='IA5 form CA')
        r = auth_client.post('/api/v2/certificates', json={
            'cn': 'form.ia5.test', 'ca_id': ca['id'], 'email': 'rene@exämple.com'})
        assert r.status_code == 400, r.get_json()
        assert r.get_json()['message'] == f'{EMAIL_MSG}; {A_LABEL}'

    def test_nothing_is_queued_for_approval(self, app, create_ca, create_user):
        from models.policy import ApprovalRequest
        from tests.test_approval_on_sign_and_renew import _drop_policy, _operator, _policy
        ca = create_ca(cn='IA5 approval gate CA')
        pid = _policy(app, ca['id'], 'ia5-gate')
        operator = _operator(app, create_user)
        try:
            r = operator.post('/api/v2/certificates', json={
                'cn': 'gate.ia5.test', 'ca_id': ca['id'], 'email': 'rené@example.com'})
            assert r.status_code == 400, r.get_json()
            assert r.get_json()['message'] == EMAIL_MSG
            with app.app_context():
                assert ApprovalRequest.query.filter_by(policy_id=pid).count() == 0
        finally:
            _drop_policy(app, pid)

    def test_a_request_already_queued_is_unissuable(self, app, create_ca):
        from api.v2.policies import UnissuableRequest, _issue_approved_certificate
        from models import ApprovalRequest
        from tests.test_approval_template_issuance import _mk_approval_id, _requester_id
        ca = create_ca(cn='IA5 approval replay CA')
        approval_id = _mk_approval_id(app, _requester_id(app), {
            'cn': 'replay.ia5.test', 'ca_id': ca['id'], 'email': 'rené@example.com'})
        with app.app_context():
            with pytest.raises(UnissuableRequest, match=r'IA5String'):
                _issue_approved_certificate(db.session.get(ApprovalRequest, approval_id))

    def test_a_non_ascii_uri_already_queued_is_unissuable(self, app, create_ca):
        """Not a bare ValueError: the vote closes the request instead of failing each time."""
        from api.v2.policies import UnissuableRequest, _issue_approved_certificate
        from models import ApprovalRequest
        from tests.test_approval_template_issuance import _mk_approval_id, _requester_id
        ca = create_ca(cn='URI approval replay CA')
        approval_id = _mk_approval_id(app, _requester_id(app), {
            'cn': 'replay.uri.test', 'ca_id': ca['id'], 'san_uri': ['https://bücher.example/é']})
        with app.app_context():
            with pytest.raises(UnissuableRequest, match=r'ASCII'):
                _issue_approved_certificate(db.session.get(ApprovalRequest, approval_id))
