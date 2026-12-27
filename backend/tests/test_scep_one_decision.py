"""One decision per SCEP request: whatever is decided while the CA signs stands, and nothing else is issued."""
import threading

import pytest

from models import Certificate, SCEPRequest, db
from services.scep.scep_service import SCEPService
from tests.test_approval_terms import _templates_removed  # noqa: F401
from tests.test_one_decision_per_request import _two_connections
from tests.test_scep_request_terms import _approve, waiting  # noqa: F401
from utils.signature_watch import rehearsing

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')


@pytest.mark.parametrize('other', ['reject', 'approve'])
def test_what_is_decided_during_the_signature_stands(app, auth_client, waiting, monkeypatch, tmp_path, other):  # noqa: F811
    request_id, _ = waiting()
    real, answers, first = SCEPService._auto_approve_request, {}, []

    def decide(kind, name):
        answers[name] = (_approve(auth_client, request_id) if kind == 'approve' else
                         auth_client.post(f'/api/v2/scep/{request_id}/reject', json={'reason': 'no'}))

    def signed_then_decided(self, *args, **kwargs):
        refid = real(self, *args, **kwargs)
        if not rehearsing() and not first:
            first.append(refid)
            with db.session.no_autoflush:  # signed, nothing written yet
                thread = threading.Thread(target=decide, args=(other, 'meanwhile'))
                thread.start()
                thread.join()
        return refid
    monkeypatch.setattr(SCEPService, '_auto_approve_request', signed_then_decided)
    with app.app_context():
        before = Certificate.query.count()
    with _two_connections(app, str(tmp_path / 'two.db')):
        decide('approve', 'first')
        assert answers['meanwhile'].status_code == 200 and answers['first'].status_code in (409, 503), answers['first'].data
        with app.app_context():
            assert db.session.get(SCEPRequest, request_id).status == ('rejected' if other == 'reject' else 'approved')
            assert Certificate.query.count() == before + (0 if other == 'reject' else 1)
            assert Certificate.query.filter_by(refid=first[0]).count() == 0
