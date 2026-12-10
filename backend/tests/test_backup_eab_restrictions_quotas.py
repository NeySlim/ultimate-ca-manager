"""A restored EAB credential keeps its validation types, profiles and quotas (#491).

NULL reads as no restriction, so a restorer that skipped them would lift every limit.
"""
import base64

import pytest

from models import db
from models.acme_models import AcmeEabCredential
from services.backup import manifest

from tests.fresh_app import fresh_app_fixtures

app, auth_client, create_ca, create_cert, create_user = fresh_app_fixtures()

PASSWORD = 'Correct-Horse-Battery-9'
KIDS = ('restore-eabq-limited', 'restore-eabq-blocked', 'restore-eabq-open')
LIMITS = {
    KIDS[0]: (['dv', 'none'], ['web'], [{'count': 10, 'window_seconds': 600, 'validation_type': None},
                                         {'count': 1, 'window_seconds': 3600, 'validation_type': 'ov'}]),
    KIDS[1]: ([], [], []),
    KIDS[2]: (None, None, None),
}


def _service():
    from services.backup_service import BackupService
    return BackupService()


def _only(*names):
    return {name: name in names for name in manifest.SECTIONS}


def _seed():
    for kid, (kinds, profiles, quotas) in LIMITS.items():
        cred = AcmeEabCredential(kid=kid, hmac_key_b64=base64.b64encode(f'{kid}-secret'.encode()).decode(),
                                 label=kid, status='active')
        cred.allowed_validation_types, cred.allowed_profiles, cred.quotas = kinds, profiles, quotas
        db.session.add(cred)
    db.session.commit()


def _cleanup():
    AcmeEabCredential.query.filter(AcmeEabCredential.kid.in_(KIDS)).delete(synchronize_session=False)
    db.session.commit()


def _limits():
    return {c.kid: (c.allowed_validation_types, c.allowed_profiles, c.quotas)
            for c in AcmeEabCredential.query.filter(AcmeEabCredential.kid.in_(KIDS))}


def test_a_restore_onto_an_empty_table_recreates_the_limits(app):
    with app.app_context():
        _cleanup()
        try:
            _seed()
            blob = _service().create_backup(PASSWORD, include=_only('acme_eab_credentials'))
            _cleanup()
            _service().restore_backup(blob, PASSWORD)
            db.session.expire_all()
            assert _limits() == LIMITS
        finally:
            _cleanup()


def test_a_restore_over_existing_rows_puts_the_limits_back(app):
    with app.app_context():
        _cleanup()
        try:
            _seed()
            blob = _service().create_backup(PASSWORD, include=_only('acme_eab_credentials'))
            for cred in AcmeEabCredential.query.filter(AcmeEabCredential.kid.in_(KIDS)):
                cred.allowed_validation_types, cred.allowed_profiles, cred.quotas = ['ev'], ['other'], None
            db.session.commit()
            _service().restore_backup(blob, PASSWORD)
            db.session.expire_all()
            assert _limits() == LIMITS
        finally:
            _cleanup()


@pytest.mark.parametrize('column', ['allowed_validation_types', 'allowed_profiles', 'quotas'])
def test_a_restore_refuses_limits_it_cannot_read(app, column):
    from services.backup.errors import BackupSchemaError
    from tests.test_backup_restore_failfast import PASSWORD as FF_PASSWORD, _forged

    with app.app_context():
        _cleanup()
        try:
            blob = _forged(['acme_eab_credentials'], acme_eab_credentials=[{
                'kid': KIDS[0], 'hmac_key_b64': base64.b64encode(b'odd-limits').decode(),
                'status': 'active', column: 42,
            }])
            with pytest.raises(BackupSchemaError) as refusal:
                _service().restore_backup(blob, FF_PASSWORD)
            assert column in str(refusal.value)
            assert AcmeEabCredential.query.filter_by(kid=KIDS[0]).first() is None
        finally:
            _cleanup()


def test_the_issuance_ledger_is_runtime_state():
    assert 'acme_eab_issuances' in manifest.EXCLUDED_TABLES
