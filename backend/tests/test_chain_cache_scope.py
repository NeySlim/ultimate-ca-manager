"""Outside a request the chain walks cost as many statements for 3 CAs as for 12: the entry
points open a cache scope for their computation, and the answers stay those of a request."""
import threading

import pytest
from sqlalchemy import event

from models import Certificate, db
from tests.chain_cache_support import MARK, cas_in_database


def _statements(app, call):
    statements, mine = [], threading.get_ident()
    with app.app_context():
        engine = db.engine

    def listener(*args):
        if threading.get_ident() == mine:
            statements.append(args[2])
    with app.app_context():
        call()  # warm-up: process-wide caches (settings, parsed CRL entries) are not the cost measured
        db.session.rollback()
        event.listen(engine, 'before_cursor_execute', listener)
        try:
            result = call()
        finally:
            event.remove(engine, 'before_cursor_execute', listener)
        db.session.rollback()
    return statements, result


def _work_queue():
    from services.dashboard_aggregates import work_queue
    return work_queue(db.session, 100)


def _own():
    from services.cert.chain_revocation import own_chain_revoked_refids
    return own_chain_revoked_refids()


def _all():
    from services.cert.chain_revocation import revoked_chain_refids
    return revoked_chain_refids()


def _bucket():
    from services.cert.chain_revocation import chain_revoked_bucket, sound_valid_condition
    return Certificate.query.filter(chain_revoked_bucket()).count(), Certificate.query.filter(
        sound_valid_condition()).count()


def _expirations():
    from services.dashboard_horizon import expirations
    return expirations(db.session, 365)


def _metrics():
    from services.metrics_service import render_metrics
    return render_metrics()


ENTRY_POINTS = {'work_queue': _work_queue, 'own_chain_revoked_refids': _own, 'revoked_chain_refids': _all,
                'chain_revoked_bucket': _bucket, 'expirations': _expirations, 'render_metrics': _metrics}


@pytest.mark.parametrize('name', sorted(ENTRY_POINTS))
def test_an_entry_point_outside_a_request_costs_the_same_for_3_and_12_cas(app, name):
    call = ENTRY_POINTS[name]
    with cas_in_database(app, 3):
        few, _ = _statements(app, call)
    with cas_in_database(app, 12):
        many, _ = _statements(app, call)
    assert len(many) == len(few), '\n'.join(many)


def test_work_queue_costs_the_same_for_1_and_6_same_key_pairs(app):
    """Records sharing a subject and key (a renewal keeping its key) are paired from the CA list
    already read, not by a lookup per record."""
    with cas_in_database(app, 3, same_key_pairs=1):
        few, _ = _statements(app, _work_queue)
    with cas_in_database(app, 3, same_key_pairs=6):
        many, _ = _statements(app, _work_queue)
    assert len(many) == len(few), '\n'.join(many)


def test_the_answers_outside_a_request_are_those_of_a_request(app):
    from models import CA
    with cas_in_database(app, 4):
        with app.app_context():
            outside = (_own(), _all(), _work_queue()['counts'])
            held = {ca.refid for ca in CA.query.filter_by(descr=MARK) if ca.on_hold}
            db.session.rollback()
        with app.test_request_context():
            inside = (_own(), _all(), _work_queue()['counts'])
            db.session.rollback()
    assert len(held) == 1 and held <= outside[0]
    assert outside == inside


def test_a_scope_ends_with_its_computation(app):
    """No cache outlives the entry point that opened it: a long scheduler context reads fresh rows."""
    from models.ca import _request_cache, cache_scope
    with app.app_context():
        assert _request_cache('_ucm_issuing_ca') is None
        with cache_scope():
            outer = _request_cache('_ucm_issuing_ca')
            outer['k'] = 1
            with cache_scope():
                assert _request_cache('_ucm_issuing_ca') is outer  # nested: the same scope
        assert _request_cache('_ucm_issuing_ca') is None
        with cache_scope():
            assert _request_cache('_ucm_issuing_ca') == {}


def test_clear_request_caches_empties_the_open_scope(app):
    from models.ca import _request_cache, cache_scope, clear_request_caches
    with app.app_context(), cache_scope():
        _request_cache('_ucm_external_hold')['_subjects'] = frozenset({'x'})
        clear_request_caches()
        assert _request_cache('_ucm_external_hold') == {}


def test_inside_a_request_the_scope_is_the_request_cache(app):
    from flask import g

    from models.ca import _request_cache, cache_scope
    with app.test_request_context():
        with cache_scope():
            _request_cache('_ucm_issuing_ca')['k'] = 1
        assert g._ucm_issuing_ca == {'k': 1}


def test_the_work_queue_reads_the_ca_list_once(app):
    """Its CRL kinds and its renewal refusal share one scope, so one read of the CA table."""
    with cas_in_database(app, 3):
        statements, _ = _statements(app, _work_queue)
    listed = [s for s in statements if 'FROM certificate_authorities ORDER BY certificate_authorities.id' in
              ' '.join(s.split())]
    assert len(listed) == 1, '\n'.join(statements)
