"""An approved WSTEP request is issued with the names its approver read, or not at all: the directory is
read again at the decision, and a name it gives since then was never judged."""
import json
import types

import pytest

from models import db
from models.policy import ApprovalRequest, CertificatePolicy
from services import approval_names
from services.ad_connector import lookup as ad_lookup
from tests.protocol_approval_support import approval_policy, approve, requests_of
from tests.test_restore_held_database import _on_sqlite, file_database, writing
from tests.test_windows_profile_cn_pattern_audit import SIDS, _identity, homonyms, patterned  # noqa: F401
from tests.test_windows_profile_routing import _issue, world  # noqa: F401
from tests.test_wstep_kerberos_no_template import MACHINE, _csr, _issued_count, _post, realm_a  # noqa: F401
from tests.windows_profile_support import windows_profiles_restored  # noqa: F401

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')
CHANGED = 'The WSTEP request can no longer be issued: its names changed since the approval request'


def _decided(auth_client, approval_id):
    return auth_client.post(f'/api/v2/approvals/{approval_id}/approve', json={'comment': 'ok'}).get_json()


@pytest.mark.parametrize('now, before_3_13, issued', [
    ('dc1.prod.test', False, False), ('hosta.c04a.test', False, True), ('dc1.prod.test', True, True)],
    ids=['renamed', 'unchanged', 'held-before-3.13'])
def test_a_machine_renamed_since_its_request_is_not_issued(app, client, auth_client, world, realm_a,  # noqa: F811
                                                           monkeypatch, now, before_3_13, issued):
    with approval_policy(app, world['cas']['A']['id'], 'names-kerberos') as pid:
        assert b'Pending' in _post(client, world, MACHINE, _csr(template_oid=realm_a['machine'])).data
        (approval_id, _s, data, _c), = requests_of(app, pid, 'wstep_request')
        assert data['names'] == ['CN:hosta.c04a.test', 'DNS:hosta.c04a.test']
        if before_3_13:
            with app.app_context():
                row = db.session.get(ApprovalRequest, approval_id)
                row.request_data = json.dumps({k: v for k, v in data.items() if k not in ('names', 'trigger_names', 'issued_terms')})
                db.session.commit()
        monkeypatch.setattr(ad_lookup, 'lookup_computer_dns_hostname', lambda config, sam: now)
        count = _issued_count(app, world)
        if issued:
            approve(auth_client, approval_id)
        else:
            body = _decided(auth_client, approval_id)
            assert body['message'] == 'Request closed' and body['data']['issue_error'] == CHANGED, body
            assert requests_of(app, pid, 'wstep_request')[0][1] == 'rejected'
        assert _issued_count(app, world) == count + issued


@pytest.mark.parametrize('renamed', [True, False])
def test_a_renewal_the_directory_renames_is_not_issued(app, client, auth_client, world, homonyms, monkeypatch,  # noqa: F811
                                                       renamed):
    from tests.test_windows_profile_renewal import _enrolled, _renew_xml
    by_sid = {sid: sam for sam, sid in SIDS.items()}
    monkeypatch.setattr(ad_lookup, 'lookup_account_by_sid', lambda config, sid: by_sid[sid])
    old, key = _enrolled(client, world, 'usera@C04A.TEST', 'names-usera')
    with approval_policy(app, world['cas']['A']['id'], 'names-renewal') as pid:
        assert b'Pending' in _renew_xml(client, old, key).data
        (approval_id, _s, data, _c), = requests_of(app, pid, 'wstep_request')
        assert data['operation'] == 'renew' and set(data['names']) == set(approval_names.object_names(old))
        if renamed:
            monkeypatch.setattr(ad_lookup, 'lookup_user_ad_identity',
                                lambda config, sam: dict(_identity('Domain Admin'), sam_account_name=sam))
            assert _decided(auth_client, approval_id)['data']['issue_error'] == CHANGED
        else:
            approve(auth_client, approval_id)


# --- what else its approver read

@pytest.mark.parametrize('field, issued', [('organization', False), ('organizational_unit', False), ('sid', False), (None, True)])
def test_an_organization_or_a_sid_changed_since_the_request_is_not_issued(app, client, auth_client, world, realm_a,  # noqa: F811
                                                                          monkeypatch, field, issued):
    pins = {'organization': 'Example', 'organizational_unit': 'IT'}

    def pin(values):
        from models.certificate_template import CertificateTemplate
        with app.app_context():
            row = CertificateTemplate.query.filter_by(name='C15 A Machine').one()
            row.pinned_subject_fields = json.dumps({'O': values['organization'], 'OU': values['organizational_unit']})
            db.session.commit()
    pin(pins)
    with approval_policy(app, world['cas']['A']['id'], 'names-changed') as pid:
        assert b'Pending' in _post(client, world, MACHINE, _csr(template_oid=realm_a['machine'])).data
        (approval_id, _s, data, _c), = requests_of(app, pid, 'wstep_request')
        assert data['organization'] == ['Example'] and data['organizational_unit'] == ['IT'] and data['requester_sid']
        if field == 'sid':
            monkeypatch.setattr(ad_lookup, 'lookup_object_sid', lambda config, sam: 'S-1-5-21-1-2-3-9999')
        elif field:
            pin({**pins, field: 'Other'})
        count = _issued_count(app, world)
        if issued:
            approve(auth_client, approval_id)
        else:
            assert _decided(auth_client, approval_id)['data']['issue_error'] == CHANGED
        assert _issued_count(app, world) == count + issued


def test_a_dns_name_the_directory_writes_otherwise_is_the_same(app, client, auth_client, world, realm_a, monkeypatch):  # noqa: F811
    """RFC 4343: case does not tell names apart, nor does the root dot."""
    with approval_policy(app, world['cas']['A']['id'], 'names-case') as pid:
        assert b'Pending' in _post(client, world, MACHINE, _csr(template_oid=realm_a['machine'])).data
        (approval_id, *_), = requests_of(app, pid, 'wstep_request')
        monkeypatch.setattr(ad_lookup, 'lookup_computer_dns_hostname', lambda config, sam: 'HOSTA.C04A.test')
        approve(auth_client, approval_id)


# --- the directory is asked before the request is held

def _written_elsewhere(app, path, approval_id):
    """Another connection writes, and on PostgreSQL to the very request: raises when it is held."""
    if path is None:
        with db.engine.connect() as other:
            other.execute(db.text("SET LOCAL lock_timeout = '300ms'"))
            other.execute(db.text('UPDATE approval_requests SET status = status WHERE id = :i'), {'i': approval_id})
            other.rollback()
        return
    with writing(path):
        pass


@pytest.mark.parametrize('operation', ['issue', 'renew'])
def test_a_write_passes_while_the_directory_answers(app, client, auth_client, world, monkeypatch, request,  # noqa: F811
                                                    tmp_path, operation):
    from tests.test_windows_profile_renewal import _enrolled, _renew_xml
    asked, target = [], {}
    names = request.getfixturevalue('homonyms' if operation == 'renew' else 'realm_a')
    fakes = {'lookup_object_sid': ad_lookup.lookup_object_sid, 'lookup_computer_dns_hostname': lambda config, sam: 'hosta.c04a.test',
             'lookup_account_by_sid': lambda config, sid: {s: sam for sam, s in SIDS.items()}[sid],
             'lookup_user_ad_identity': ad_lookup.lookup_user_ad_identity}
    if operation == 'renew':
        monkeypatch.setattr(ad_lookup, 'lookup_account_by_sid', fakes['lookup_account_by_sid'])
        old, key = _enrolled(client, world, 'usera@C04A.TEST', 'names-usera')
    with approval_policy(app, world['cas']['A']['id'], 'names-slow') as pid:
        r = _renew_xml(client, old, key) if operation == 'renew' else _post(
            client, world, MACHINE, _csr(template_oid=names['machine']))
        assert b'Pending' in r.data
        (approval_id, *_), = requests_of(app, pid, 'wstep_request')

        def slow(name, fake):
            def ask(*args, **kwargs):
                asked.append(name)
                _written_elsewhere(app, target['path'], approval_id)
                return fake(*args, **kwargs)
            ask.__name__ = name
            return ad_lookup.kept(ask)
        for name, fake in fakes.items():
            monkeypatch.setattr(ad_lookup, name, slow(name, fake))
        if _on_sqlite(app):
            target['path'] = str(tmp_path / 'slow.db')
            with file_database(app, target['path'], connect_args={'timeout': 0.3}):
                approve(auth_client, approval_id)
                # Read while the file is open: the session database has not seen the decision
                assert requests_of(app, pid, 'wstep_request')[0][1] == 'approved'
        else:
            target['path'] = None
            approve(auth_client, approval_id)
        assert asked and len(asked) == len(set(asked)), asked


def test_a_vote_that_issues_nothing_is_given_to_what_the_directory_says_now(app, client, auth_client, world, realm_a):  # noqa: F811
    with approval_policy(app, world['cas']['A']['id'], 'names-votes') as pid:
        with app.app_context():
            db.session.get(CertificatePolicy, pid).min_approvers = 2
            db.session.commit()
        assert b'Pending' in _post(client, world, MACHINE, _csr(template_oid=realm_a['machine'])).data
        (approval_id, *_), = requests_of(app, pid, 'wstep_request')
        before = len(world['asked'])
        voted = _decided(auth_client, approval_id)['data']
        # Asked once, before the row is held: the vote bears on terms the directory has its part in
        assert voted['status'] == 'pending' and voted['approvals'][0]['terms'] and len(world['asked']) == before + 1


def test_a_question_not_asked_before_the_lock_is_not_answered():
    asked = []
    ask = ad_lookup.kept(lambda config, name: asked.append(name) or name)
    with ad_lookup.answers_kept() as answers:
        assert ask(None, 'a') == 'a'
        answers.sealed = True
        assert ask(None, 'a') == 'a' and ask(None, 'b') is ad_lookup.UNREACHABLE
    assert ask(None, 'b') == 'b' and asked == ['a', 'b']


def test_every_question_to_the_directory_is_kept():
    for name in ('lookup_computer_dns_hostname', 'lookup_computer_identity', 'lookup_object_sid', 'lookup_account_by_sid',
                 'lookup_user_ad_identity', 'is_member_of_group'):
        with ad_lookup.answers_kept() as answers:
            answers.sealed = True
            assert getattr(ad_lookup, name)(types.SimpleNamespace(id=1), 'x', *(['g'] if name == 'is_member_of_group' else [])
                                            ) is ad_lookup.UNREACHABLE


@pytest.mark.parametrize('fails', [False, True])
def test_the_directory_is_asked_outside_any_transaction_and_only_then(app, monkeypatch, fails):
    from services import protocol_approval
    asked = []
    ask = ad_lookup.kept(lambda config, name: asked.append(name) or name)

    def go_through(_approval, _data):
        db.session.add(ApprovalRequest(request_type='wstep_request', status='pending', request_data='{"left": "behind"}'))
        db.session.flush()
        ask(None, 'known')
        if fails:
            raise ValueError('refused')
    monkeypatch.setattr(protocol_approval, '_handler', lambda _type: types.SimpleNamespace(ask=go_through))
    with app.app_context():
        with protocol_approval.directory_asked(ApprovalRequest(id=1, request_type='wstep_request', request_data='{}')):
            assert not db.session().in_transaction()
            assert ask(None, 'known') == 'known' and ask(None, 'other') is ad_lookup.UNREACHABLE
        assert ApprovalRequest.query.filter(ApprovalRequest.request_data.like('%behind%')).count() == 0
    assert asked == ['known']
