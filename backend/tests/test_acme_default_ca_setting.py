"""The default ACME CA setting (#493): saved as text whatever the client sends, and read
as text even when a row holds a number."""
from sqlalchemy import event
from sqlalchemy.orm import Session

from tests.conftest import assert_success


def _patch(client, body):
    return client.patch('/api/v2/acme/settings', json=body)


def test_a_number_from_the_page_is_flushed_as_text(app, auth_client, create_ca):
    ca = create_ca(cn='ACME default by number')
    flushed = []

    def grab(session, *_):
        flushed.extend(o.value for o in list(session.new) + list(session.dirty)
                       if getattr(o, 'key', None) == 'acme.issuing_ca_id')
    event.listen(Session, 'before_flush', grab)
    try:
        assert_success(_patch(auth_client, {'issuing_ca_id': ca['id']}))
    finally:
        event.remove(Session, 'before_flush', grab)
    assert str(ca['id']) in flushed and not any(isinstance(v, int) for v in flushed)


def test_a_row_holding_a_number_is_read_as_the_ca_it_names(app, create_ca):
    ca = create_ca(cn='ACME default held as a number')
    with app.app_context():
        from models import SystemConfig, db
        from services.acme.caa_identities import acme_issues_in_mode
        from services.cabf.profile import acme_cas_that_may_sign, acme_issuing_cas
        row = SystemConfig.query.filter_by(key='acme.issuing_ca_id').first()
        if row is None:
            row = SystemConfig(key='acme.issuing_ca_id')
            db.session.add(row)
        row.value = ca['id']
        assert [c.id for c in acme_issuing_cas()][:1] == [ca['id']]
        assert [c.id for c in acme_cas_that_may_sign()][:1] == [ca['id']]
        assert acme_issues_in_mode() is False       # read, not the strict answer of an error
        from models import CA
        from services.acme.mixins.issuance import IssuanceMixin
        assert IssuanceMixin()._resolve_ca_for_domains([]) == db.session.get(CA, ca['id']).refid
        db.session.rollback()
