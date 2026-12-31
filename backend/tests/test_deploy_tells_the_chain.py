"""A deployment that delivers an incomplete chain succeeds and says so, in its result and in the audit."""
import uuid

import pytest

from models import AuditLog, CA, DeployBinding, DeployDelivery, DeployTarget, db
from security.encryption import encrypt_text
from services.deploy import http as deploy_http
from services.deploy import ssh as deploy_ssh
from tests.chain_pki_support import Pki, dn, pem

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')


@pytest.fixture
def push(app, auth_client, monkeypatch):
    """Deploy the leaf of a PKI and answer (the response data, what reached the target)."""
    sent, made = [], []

    class Client:
        def close(self):
            pass
    monkeypatch.setattr(deploy_ssh.PushClock, 'connect', lambda *a, **k: (Client(), None))
    monkeypatch.setattr(deploy_ssh, 'push_files', lambda _client, files: sent.extend(files))
    monkeypatch.setattr(deploy_ssh, 'run_command', lambda *a: (made[0][2], ''))
    monkeypatch.setattr(deploy_http, '_request', lambda *a: (sent.append(a), (200, ''))[1])

    def go(cert_id, body=None, reload_exit=None, **paths):
        with app.app_context():
            target = DeployTarget(name=f'chain-{uuid.uuid4().hex[:8]}', host='127.0.0.1', port=22, username='ucm',
                                  private_key=encrypt_text('x'), enabled=True)
            if body is not None:
                target.kind, target.url, target.http_method, target.body_template = (
                    'http', 'https://api.example.test/x', 'PUT', body)
            db.session.add(target)
            db.session.flush()
            binding = DeployBinding(target_id=target.id, certificate_id=cert_id, enabled=True, **paths,
                                    reload_command='reload' if reload_exit is not None else None)
            db.session.add(binding)
            db.session.commit()
            made.append((target.id, binding.id, reload_exit))
        r = auth_client.post(f'/api/v2/deploy/bindings/{made[-1][1]}/deploy')
        with app.app_context():
            row = DeployDelivery.query.filter_by(binding_id=made[-1][1]).first()
            entry = AuditLog.query.filter_by(action='deploy_push', resource_id=str(made[-1][0])).first()
            return r.status_code, row.get_detail() or {}, entry.details
    go.sent = sent
    yield go
    with app.app_context():
        for target_id, binding_id, _ in made:
            DeployDelivery.query.filter_by(binding_id=binding_id).delete()
            DeployBinding.query.filter_by(id=binding_id).delete()
            DeployTarget.query.filter_by(id=target_id).delete()
        db.session.commit()


@pytest.fixture
def pki():
    return Pki()


@pytest.mark.parametrize('how', [{'fullchain_path': '/etc/ssl/full.pem'}, {'body': '{"c": {{chain_pem | json}}}'},
                                 {'body': '{"c": {{fullchain_pem | json}}}'}])
@pytest.mark.parametrize('known, missing, position', [
    ('none', 'inter', 'direct'), ('inter', 'root', 'upper'), ('all', None, None)])
def test_an_incomplete_chain_is_told_and_the_push_succeeds(app, push, pki, how, known, missing, position):
    with app.app_context():
        root = pki.hold(pki.root) if known == 'all' else None
        cert_id = pki.store_leaf(pki.hold(pki.inter, parent=root) if known != 'none' else None)
    status, detail, audited = push(cert_id, **how)
    assert status == 200 and push.sent
    if missing is None:
        assert 'chain_incomplete' not in detail and 'incomplete' not in audited
        return
    name = dn(getattr(pki, missing))
    assert detail['chain_incomplete'] == {'missing_issuer': name, 'position': position}
    assert name in audited


@pytest.mark.parametrize('how', [{'cert_path': '/etc/ssl/cert.pem'}, {'body': '{"c": {{cert_pem | json}}}'}])
def test_a_push_without_a_chain_says_nothing(app, push, pki, how):
    with app.app_context():
        cert_id = pki.store_leaf()
    status, detail, _ = push(cert_id, **how)
    assert status == 200 and 'chain_incomplete' not in detail


def test_a_push_whose_reload_fails_says_it_too(app, push, pki):
    """The file has reached the host."""
    with app.app_context():
        cert_id = pki.store_leaf()
    status, detail, _ = push(cert_id, fullchain_path='/etc/ssl/full.pem', reload_exit=1)
    assert status == 502 and detail['chain_incomplete']['missing_issuer'] == dn(pki.inter)


@pytest.mark.parametrize('error', [RuntimeError, ValueError])
def test_a_chain_that_cannot_be_built_is_told(app, push, pki, monkeypatch, error):
    from api.v2.certificates import export
    with app.app_context():
        cert_id = pki.store_leaf(pki.hold(pki.inter))

    def broken(*_a, **_k):
        raise error('no chain')
    monkeypatch.setattr(export, 'chain_and_gap', broken)
    status, detail, audited = push(cert_id, fullchain_path='/etc/ssl/full.pem')
    assert status == 200 and push.sent[0][1].decode().strip() == pem(pki.leaf).strip()
    assert detail['chain_incomplete'] == {'missing_issuer': dn(pki.inter), 'position': 'not-built'}
    assert 'its chain could not be built' in audited
