"""The key of a SCEP RA certificate is one UCM generated: it is kept in generated_keys, so a
CA in CA/Browser Forum mode refuses a later request for it (#481, #483, BR 6.1.1.3)."""
import uuid

import pytest

from models import CA, db
from models.generated_key import key_generated_by_ucm
from models.scep import ScepProfile
from services.scep import ra_cert

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')


@pytest.fixture
def profile_id(app, create_ca):
    ca_id = create_ca(cn=f'SCEP RA generated {uuid.uuid4().hex[:6]}')['id']
    with app.app_context():
        tag = uuid.uuid4().hex[:8]
        profile = ScepProfile(name=f'rag-{tag}', url_slug=f'rag-{tag}',
                              ca_refid=db.session.get(CA, ca_id).refid, ra_enabled=True)
        db.session.add(profile)
        db.session.commit()
        pid = profile.id
        db.session.remove()
    return pid


def test_issued_and_rotated_ra_keys_are_recorded(app, profile_id):
    with app.app_context():
        key, _ = ra_cert.ra_for_profile(db.session.get(ScepProfile, profile_id))
        assert key_generated_by_ucm(key.public_key())
        rotated, _ = ra_cert.ra_for_profile(db.session.get(ScepProfile, profile_id), force=True)
        assert rotated.public_key() != key.public_key()
        db.session.remove()
        assert key_generated_by_ucm(rotated.public_key())
