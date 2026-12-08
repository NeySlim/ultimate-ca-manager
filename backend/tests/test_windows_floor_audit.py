"""#477: what the issuance audit says of a template under the hour floor of Windows enrollment."""
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from models import Certificate, db
from models.certificate_template import CertificateTemplate
from services.windows_profiles import floor_audit_details
from tests.fixtures.templates import delete_templates
from utils.datetime_utils import CERT_NOT_BEFORE_SKEW

FLOOR = '; template "{}" asks 15 minute(s), raised to the 1 hour(s) floor of Windows enrollment'


@pytest.fixture
def short_template(app):
    with app.app_context():
        t = CertificateTemplate(name=f'floor-audit-{uuid.uuid4().hex[:6]}', template_type='client_auth',
                                validity_days=1, validity_seconds=900, is_active=True, extensions_template='{}')
        db.session.add(t)
        db.session.commit()
        tid, name = t.id, t.name
    yield tid, name
    with app.app_context():
        Certificate.query.filter(Certificate.descr.like('floor-audit-%')).delete(synchronize_session=False)
        delete_templates([tid])
        db.session.commit()


def _row(serial, caref, template_id):
    return Certificate(refid=uuid.uuid4().hex, descr=f'floor-audit-{uuid.uuid4().hex[:6]}', crt='x',
                       subject='CN=x', issuer='CN=x', serial_number=str(serial), caref=caref,
                       template_id=template_id)


def _cert(serial, seconds):
    """An issued certificate lasting *seconds* past the backdate of its notBefore."""
    start = datetime(2026, 12, 1, tzinfo=timezone.utc)
    return SimpleNamespace(serial_number=serial, not_valid_before_utc=start,
                           not_valid_after_utc=start + CERT_NOT_BEFORE_SKEW + timedelta(seconds=seconds))


@pytest.mark.parametrize('seconds, issued', [
    (3600, ''),
    (1800, ', issued for 30 minute(s)'),
    # Rounded to the minute it would read as the floor: the seconds are given
    (3590, ', issued for 59 minute(s) 50 second(s)'),
    (3570, ', issued for 59 minute(s) 30 second(s)'),
])
def test_the_duration_applied_never_reads_as_the_floor_it_missed(app, short_template, seconds, issued):
    tid, name = short_template
    serial = uuid.uuid4().int >> 64
    caref = uuid.uuid4().hex
    with app.app_context():
        db.session.add(_row(serial, caref, tid))
        db.session.commit()
        assert floor_audit_details(_cert(serial, seconds), caref) == FLOOR.format(name) + issued


def test_the_template_is_read_from_the_row_of_the_issuing_ca(app, short_template):
    """A serial another CA also holds never lends that row's template to the entry."""
    tid, name = short_template
    serial = uuid.uuid4().int >> 64
    other, issuing = uuid.uuid4().hex, uuid.uuid4().hex
    with app.app_context():
        # The other CA's row, without template, written first
        db.session.add(_row(serial, other, None))
        db.session.commit()
        db.session.add(_row(serial, issuing, tid))
        db.session.commit()
        assert floor_audit_details(_cert(serial, 3600), issuing) == FLOOR.format(name)
        assert floor_audit_details(_cert(serial, 3600), other) == ''
