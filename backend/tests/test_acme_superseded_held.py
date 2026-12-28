"""Turning on the revocation of superseded ACME certificates does not go round the approval a policy requires:
for anyone but an administrator, a certificate a policy holds is left, and counted. On SQLite and PostgreSQL."""
import json
from datetime import timedelta

import pytest

from models import AuditLog, Certificate, db
from models.acme_models import AcmeAccount, AcmeOrder
from tests.test_approval_revoke_renew import _json, _login, scoped  # noqa: F401  (fixture)
from tests.test_related_certificates_pair import _restore_config, _set_config
from utils.datetime_utils import utc_now

pytestmark = pytest.mark.usefixtures('drop_new_users')


@pytest.fixture
def superseded(app, scoped, create_ca):  # noqa: F811
    """``(held, free)``: two certificates an ACME order replaced, the first of a CA whose revocations need approval."""
    ca, _policy = scoped('acme-superseded')
    other = create_ca(cn='acme-superseded free CA')
    pairs = [[scoped.cert(of, f'{n}-{name}.superseded.test') for n in ('old', 'new')]
             for name, of in (('held', ca), ('free', other))]
    previous = _set_config(app, 'acme.revoke_on_renewal', 'false')
    with app.app_context():
        account = AcmeAccount(jwk='{}', jwk_thumbprint='acme-superseded-held')
        db.session.add(account)
        db.session.flush()
        for old, new in pairs:
            for cert_id, days in ((old, 1), (new, 0)):
                db.session.add(AcmeOrder(
                    account_id=account.account_id, status='valid', certificate_id=cert_id,
                    identifiers=json.dumps([{'type': 'dns', 'value': f'{old}.superseded.test'}]),
                    created_at=utc_now() - timedelta(days=days)))
        db.session.commit()
    yield [old for old, _new in pairs]
    _restore_config(app, 'acme.revoke_on_renewal', previous)
    with app.app_context():
        AcmeOrder.query.filter(AcmeOrder.certificate_id.in_(sum(pairs, []))).delete(synchronize_session=False)
        AcmeAccount.query.filter_by(jwk_thumbprint='acme-superseded-held').delete()
        db.session.commit()


def _sweep(app, client, superseded):
    """``(counts of the answer, which of superseded are revoked, the audit entry)``."""
    r = _json(client, 'patch', '/api/v2/acme/settings', {'revoke_on_renewal': True, 'revoke_superseded': True})
    assert r.status_code == 200, r.data
    data = r.get_json()['data']
    with app.app_context():
        entry = AuditLog.query.filter_by(action='acme_settings_update').order_by(AuditLog.id.desc()).first()
        return ((data['revoked_count'], data['held_count']),
                [bool(db.session.get(Certificate, i).revoked) for i in superseded], entry.details)


def test_an_operator_leaves_what_a_policy_holds(app, create_user, superseded):
    operator, _user = _login(app, create_user)
    counts, revoked, told = _sweep(app, operator, superseded)
    assert (counts, revoked) == ((1, 1), [False, True])
    assert 'revoked 1 superseded cert(s)' in told and '1 left valid: their revocation needs approval' in told


def test_an_administrator_revokes_them_all(app, auth_client, superseded):
    counts, revoked, told = _sweep(app, auth_client, superseded)
    assert (counts, revoked) == ((2, 0), [True, True])
    assert 'left valid' not in told
