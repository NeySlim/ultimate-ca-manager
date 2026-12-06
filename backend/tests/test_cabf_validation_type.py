"""CA/Browser Forum validation type (#477): the reserved policy OID of a template
is emitted first, never beside anyPolicy, carries the CA's CPS URI when the CA
has no policy of its own, survives renewal and is read back from a certificate."""
import datetime

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from utils import qc_statements as qc

DV, OV, IV, EV = '2.23.140.1.2.1', '2.23.140.1.2.2', '2.23.140.1.2.3', '2.23.140.1.1'
CPS = 'https://ca.example.test/cps'
QCP_W = '0.4.0.194112.1.4'


def _infos(ext):
    return [(p.policy_identifier.dotted_string, p.policy_qualifiers) for p in ext]


def _cert(infos, ca=False):
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'vt.example.test')])
    builder = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
               .public_key(key.public_key()).serial_number(x509.random_serial_number())
               .not_valid_before(datetime.datetime(2026, 1, 1))
               .not_valid_after(datetime.datetime(2027, 1, 1))
               .add_extension(x509.BasicConstraints(ca, None), critical=True))
    if infos:
        builder = builder.add_extension(x509.CertificatePolicies([
            x509.PolicyInformation(x509.ObjectIdentifier(o), q) for o, q in infos]), critical=False)
    return builder.sign(key, hashes.SHA256())


class TestWithoutReservedOidNothingChanges:
    """The DER of a template without a reserved OID is the one UCM emitted before."""

    def test_ca_any_policy(self):
        ext = qc.build_certificate_policies(CPS, None, ['0.4.0.194112.1.2', '1.2.3.4'])
        assert ext.public_bytes().hex() == (
            '304530310604551d20003029302706082b06010505070201161b68747470733a2f2f63612e6578616d'
            '706c652e746573742f6370733009060704008bec400102300506032a0304')

    def test_ca_own_oid(self):
        ext = qc.build_certificate_policies(CPS, '1.2.3.4', ['0.4.0.194112.1.2', '1.2.3.4'])
        assert ext.public_bytes().hex() == (
            '303d303006032a03043029302706082b06010505070201161b68747470733a2f2f63612e6578616d70'
            '6c652e746573742f6370733009060704008bec400102')

    def test_without_cps(self):
        ext = qc.build_certificate_policies(None, None, ['0.4.0.194112.1.0', '1.2.3.5'])
        assert ext.public_bytes().hex() == '30123009060704008bec400100300506032a0305'


class TestReservedOid:
    @pytest.mark.parametrize('ca_oid', [None, qc.ANY_POLICY_OID])
    def test_any_policy_gives_way_and_the_cps_uri_moves_to_the_reserved_oid(self, ca_oid):
        ext = qc.build_certificate_policies(CPS, ca_oid, [QCP_W, OV])
        assert _infos(ext) == [(OV, [CPS]), (QCP_W, None)]

    @pytest.mark.parametrize('ca_oid', [DV, OV])
    def test_a_reserved_oid_of_the_ca_gives_way_to_the_template(self, ca_oid):
        assert _infos(qc.build_certificate_policies(CPS, ca_oid, [OV])) == [(OV, [CPS])]

    def test_an_own_ca_oid_follows_the_reserved_one_with_its_cps(self):
        ext = qc.build_certificate_policies(CPS, '1.2.3.4', ['1.2.3.9', EV, '1.2.3.4'])
        assert _infos(ext) == [(EV, None), ('1.2.3.4', [CPS]), ('1.2.3.9', None)]

    def test_without_cps_the_reserved_oid_still_comes_first(self):
        ext = qc.build_certificate_policies(None, None, ['1.2.3.9', IV])
        assert _infos(ext) == [(IV, None), ('1.2.3.9', None)]

    def test_a_stored_conflict_loses_no_oid(self):
        ext = qc.build_certificate_policies(CPS, None, [DV, '1.2.3.9', OV])
        assert _infos(ext) == [(DV, [CPS]), ('1.2.3.9', None), (OV, None)]


    @pytest.mark.parametrize('cps,ca_oid,extras,expected', [
        (CPS, None, [qc.ANY_POLICY_OID, OV], [(OV, [CPS])]),
        (CPS, '1.2.3.4', [OV, qc.ANY_POLICY_OID], [(OV, None), ('1.2.3.4', [CPS])]),
        (None, None, [qc.ANY_POLICY_OID, DV, '1.2.3.9'], [(DV, None), ('1.2.3.9', None)]),
        (CPS, DV, [qc.ANY_POLICY_OID], [(DV, [CPS])]),
        (CPS, OV, ['1.2.3.9', qc.ANY_POLICY_OID], [(OV, [CPS]), ('1.2.3.9', None)])])
    def test_any_policy_listed_by_the_template_is_left_out(self, cps, ca_oid, extras, expected):
        """BR 7.1.2.7.9: anyPolicy MUST NOT appear beside a reserved OID, whoever lists it."""
        assert _infos(qc.build_certificate_policies(cps, ca_oid, extras)) == expected

    def test_a_ca_oid_unused_without_cps_uri_leaves_any_policy(self):
        assert _infos(qc.build_certificate_policies(None, DV, [qc.ANY_POLICY_OID])) == [
            (qc.ANY_POLICY_OID, None)]

    def test_without_reserved_oid_a_listed_any_policy_stays(self):
        ext = qc.build_certificate_policies(CPS, '1.2.3.4', [qc.ANY_POLICY_OID])
        assert _infos(ext) == [('1.2.3.4', [CPS]), (qc.ANY_POLICY_OID, None)]


class TestConflictCheck:
    @pytest.mark.parametrize('oids', [[qc.ANY_POLICY_OID, DV], [EV, ' 2.5.29.32.0 ']])
    def test_any_policy_beside_a_reserved_oid_is_refused(self, oids):
        err = qc.reserved_policy_error(oids)
        assert err and qc.ANY_POLICY_OID in err

    def test_any_policy_alone_is_accepted(self):
        assert qc.reserved_policy_error([qc.ANY_POLICY_OID, '1.2.3.4']) is None

    def test_two_reserved_oids_are_refused(self):
        err = qc.reserved_policy_error([DV, '1.2.3.4', EV])
        assert err and DV in err and EV in err

    @pytest.mark.parametrize('oids', [None, [], [DV], ['1.2.3.4', EV], 'not-a-list'])
    def test_one_or_none_is_accepted(self, oids):
        assert qc.reserved_policy_error(oids) is None

    def test_the_oid_validator_still_accepts_a_stored_conflict(self):
        assert qc.validate_policy_oids([DV, OV]) == []
        assert qc.template_policy_oids({'certificate_policies': [DV, OV]}) == [DV, OV]


class TestCarriedOnRenewal:
    def test_the_reserved_oid_with_the_cps_uri_is_carried(self):
        cert = _cert([(OV, [CPS]), (QCP_W, None)])
        assert qc.carried_policy_oids(cert, None, [OV, QCP_W]) == [OV, QCP_W]

    def test_the_ca_own_policy_is_left_to_the_ca(self):
        cert = _cert([(EV, None), ('1.2.3.4', [CPS])])
        assert qc.carried_policy_oids(cert, '1.2.3.4', [EV, '1.2.3.4']) == [EV]

    def test_an_any_policy_carried_beside_the_type_is_not_reissued(self):
        cert = _cert([(OV, None), ('1.2.3.4', [CPS]), (qc.ANY_POLICY_OID, None)])
        carried = qc.carried_policy_oids(cert, '1.2.3.4', [OV, qc.ANY_POLICY_OID])
        assert _infos(qc.build_certificate_policies(CPS, '1.2.3.4', carried)) == [
            (OV, None), ('1.2.3.4', [CPS])]

    def test_a_type_the_template_no_longer_lists_is_dropped(self):
        assert qc.carried_policy_oids(_cert([(OV, [CPS])]), None, [DV]) == []


class TestValidationTypeOfACertificate:
    @pytest.mark.parametrize('oid,expected', [(DV, 'dv'), (OV, 'ov'), (IV, 'iv'), (EV, 'ev')])
    def test_each_type(self, oid, expected):
        assert qc.certificate_validation_type(_cert([(QCP_W, None), (oid, [CPS])])) == expected

    @pytest.mark.parametrize('infos', [None, [('1.2.3.4', None)], [(DV, None), (OV, None)]])
    def test_none_or_several(self, infos):
        assert qc.certificate_validation_type(_cert(infos)) is None

    def test_a_ca_certificate_has_none(self):
        assert qc.certificate_validation_type(_cert([(OV, None)], ca=True)) is None


class TestDisplay:
    @pytest.mark.parametrize('oid,name', [
        (DV, 'domain-validated'), (OV, 'organization-validated'),
        (IV, 'individual-validated'), (EV, 'ev-guidelines')])
    def test_the_policy_list_names_the_reserved_oids(self, oid, name):
        from utils.cert_extensions import parse_certificate_extensions
        pem = _cert([(oid, None)]).public_bytes(serialization.Encoding.PEM).decode()
        policies = parse_certificate_extensions(pem)['certificate_policies']['policies']
        assert policies == [{'oid': oid, 'name': name}]

    def test_a_loaded_certificate_is_parsed_without_reading_pem_again(self):
        from utils.cert_extensions import load_certificate, parse_certificate_extensions
        cert = _cert([(OV, [CPS])])
        pem = cert.public_bytes(serialization.Encoding.PEM).decode()
        assert load_certificate(cert) is cert
        assert parse_certificate_extensions(cert) == parse_certificate_extensions(pem) != {}
