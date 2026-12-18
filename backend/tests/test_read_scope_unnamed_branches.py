"""The names kept from a caller whose read:cas is limited (#504), helper by helper.

write:cas holds read:cas on every CA, so the routes that reach these helpers never meet such a
caller today; each branch is kept as defence in depth and is checked here under a request whose
read:cas is held on one CA only, as ``auth.unified`` records it on a route not declared ``ca_scoped``.
"""
import base64
import uuid
from types import SimpleNamespace

import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from flask import g

from tests.test_ca_parent_confirmation import _rsa_pem as _signed_pem
from tests.test_cabf_mode import no_caa, protocol_base_url  # noqa: F401 - fixtures

READ_ID = 900001


@pytest.fixture
def limited(app):
    """A request whose read:cas covers READ_ID only, with no permission held on every CA."""
    with app.test_request_context():
        g.permissions = ['read:certificates']
        g.ca_scope = {}
        g.ca_scope_held = {'read:cas': frozenset({READ_ID})}
        yield


def _rsa_pem(cn, issuer_cn=None):
    return _signed_pem(cn, rsa.generate_private_key(65537, 2048), issuer_cn)


def _ca(ca_id, name=None, pem=None):
    crt = base64.b64encode(pem.encode() if isinstance(pem, str) else pem).decode() if pem else None
    return SimpleNamespace(id=ca_id, descr=name or f'Hidden {uuid.uuid4().hex[:6]}', caref=None, crt=crt,
                           refid=uuid.uuid4().hex, cdp_enabled=False)


class TestParentConfirmation:
    def test_named_hides_the_former_parent_outside_the_scope(self, limited):
        from services.ca import parent_confirmation
        hidden, shown = _ca(READ_ID + 1), _ca(READ_ID)
        assert parent_confirmation.named(hidden, 'its former parent') == 'its former parent'
        assert parent_confirmation.named(shown, 'its former parent') == f'"{shown.descr}"'

    def test_confirm_answers_a_parent_outside_the_scope_as_absent(self, limited):
        from services.ca import parent_confirmation
        ca = _ca(READ_ID, pem=_rsa_pem(f'Child {uuid.uuid4().hex[:6]}', 'Some Issuer'))
        parent = _ca(READ_ID + 1, pem=_rsa_pem('Some Issuer'))
        with pytest.raises(parent_confirmation.ConfirmationRefused) as caught:
            parent_confirmation.confirm(ca, parent, 'tester')
        assert (caught.value.status, caught.value.message) == (404, 'Parent CA not found')

    def test_confirm_does_not_name_a_proposed_parent_outside_the_scope(self, limited, monkeypatch):
        from services.ca import parent_confirmation
        ca = _ca(READ_ID + 2, pem=_rsa_pem(f'Child {uuid.uuid4().hex[:6]}', 'Some Issuer'))
        given = _ca(READ_ID, name='Given Parent', pem=_rsa_pem('Some Issuer'))
        hidden = _ca(READ_ID + 1)
        monkeypatch.setattr(parent_confirmation, 'signature_verdict',
                            lambda *a: (parent_confirmation.UNVERIFIABLE, 'GOST'))
        monkeypatch.setattr(parent_confirmation, 'proposal_for',
                            lambda *a: parent_confirmation.Proposal(hidden, 'GOST'))
        with pytest.raises(parent_confirmation.ConfirmationRefused) as caught:
            parent_confirmation.confirm(ca, given, 'tester')
        assert caught.value.message == ('"Given Parent" is not the proposed parent of this CA: '
                                        'the proposed parent is outside your read:cas scope')
        assert hidden.descr not in caught.value.message


def test_cross_certificate_revocation_does_not_name_the_issuer(limited, monkeypatch):
    from services.ca import cross_certs
    from services.ocsp_service import OCSPService
    monkeypatch.setattr(OCSPService, 'invalidate_cached_responses', lambda *a, **kw: None)
    issuer = _ca(READ_ID + 1)
    warnings = cross_certs._publish_revocation(issuer, SimpleNamespace(serial_number='01'), 'tester')
    assert warnings == ['CDP is disabled on the issuing CA: '
                        'relying parties learn the revocation through OCSP only.']


def test_opnsense_import_does_not_name_a_holder_outside_the_scope(limited):
    from api.v2.import_opnsense import _held_ca_ref
    shown = _ca(READ_ID)
    assert _held_ca_ref(_ca(READ_ID + 1)) is None
    assert _held_ca_ref(shown) == {'id': READ_ID, 'name': shown.descr}


@pytest.mark.usefixtures('drop_new_cas_and_certificates', 'no_caa', 'protocol_base_url')
def test_cross_signing_refusal_does_not_name_the_subject(app, create_ca):
    from models import CA, db
    from services.cabf import CabfRefused
    from services.ca.cross_signing import cross_sign
    from tests.test_cabf_mode import _mode_ca
    issuer = _mode_ca(app, create_ca)
    subject = create_ca(cn=f'Plain hidden cross {uuid.uuid4().hex[:6]}')
    with app.test_request_context():
        g.permissions = []
        g.ca_scope = {}
        g.ca_scope_held = {'read:cas': frozenset({issuer['id']})}
        with pytest.raises(CabfRefused) as caught:
            cross_sign(db.session.get(CA, issuer['id']), db.session.get(CA, subject['id']))
    [found] = [v for v in caught.value.violations if v.code == 'cabf.cross_subject_not_in_mode']
    assert found.params == {'variant': 'unnamed'}
    assert str(found.message).startswith('The subject CA is not in CA/Browser Forum mode')
    assert subject['descr'] not in str(caught.value)
