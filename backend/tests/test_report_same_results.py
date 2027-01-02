"""The reports give the results they gave when they loaded whole tables (tests/report_old_code.py).

Named differences of the PDF data: ``all_certs`` is gone (no section read it); the expiring
certificates are ``expiring_30_count``, ``expiring_7_count`` and the first twenty in
``expiring_30``; ``lifetime_days`` comes sorted; ties of equal dates follow the ids."""
import json
import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select, update

from models import AuditLog, CA, Certificate, db
from services.compliance_sql import lifetime_days
from services.report_service import ReportService
from services import report_service
from services.reporting import formatters
from services.reporting.pdf_generator import build_pdf
from tests import report_dataset, report_old_code
from utils.datetime_utils import utc_now

NOW = utc_now().replace(microsecond=0)
PARK = 330


@pytest.fixture(scope='module')
def material():
    return report_dataset.pems(), report_dataset.csrs()


@pytest.fixture
def frozen(monkeypatch):
    clock = lambda: NOW  # noqa: E731
    for name in ('services.reporting.formatters', 'services.report_service', 'utils.days_remaining',
                 'utils.cert_status', 'models.certificate', 'models.ca'):
        monkeypatch.setattr(f'{name}.utc_now', clock)
    monkeypatch.setattr(report_old_code, 'utc_now', clock)


@pytest.fixture(params=[1, 2, 3])
def park(app, request, material, frozen):
    certs, requests = material
    with app.app_context():
        report_dataset.cleanup()
        cas = report_dataset.add_authorities()
        report_dataset.add_park(request.param, NOW, PARK, certs, requests, [c.refid for c in cas])
        report_dataset.add_audit(request.param, NOW)
        db.session.commit()
        if db.engine.dialect.name == 'postgresql':  # one plan for both reads: no order is asked of some
            with db.engine.connect().execution_options(isolation_level='AUTOCOMMIT') as connection:
                connection.exec_driver_sql('ANALYZE certificates, certificate_authorities')
        db.session.remove()
        try:
            where = (Certificate.descr.like(f'{report_dataset.PREFIX}%'),)
            ca_where = (CA.descr.like(f'{report_dataset.PREFIX}%'),)
            yield where, ca_where
        finally:
            db.session.rollback()
            report_dataset.cleanup()


def _comparable(data):
    data = dict(data)
    data.pop('all_certs', None)
    data.pop('version', None)
    rows = data['expiring_30']
    data['expiring_30_count'] = data.get('expiring_30_count', len(rows))
    sevens = data.pop('expiring_7', None)
    data['expiring_7_count'] = data.get('expiring_7_count', len(sevens or ()))
    data['expiring_30'] = [
        (c.id, c.descr, c.subject_cn, c.issuer, c.key_algo, c.valid_to)
        for c in sorted(rows, key=lambda c: (c.valid_to, c.id))[:20]]
    data['lifetime_days'] = sorted(data['lifetime_days'])
    data['ca_list'] = [(c.id, c.descr, c.key_type, c.is_root, c.common_name, c.subject) for c in data['ca_list']]
    return data


def test_the_pdf_data_is_unchanged(park):
    where, ca_where = park
    old = _comparable(report_old_code.collect_report_data(where, ca_where))
    db.session.remove()
    new = _comparable(formatters.collect_report_data(where, ca_where))
    # the park reaches what it claims to
    assert old['total_certs'] >= 270 and old['expiring_30_count'] > 20 and old['expiring_7_count'] > 0
    assert set(old['status_counts']) == {'valid', 'expiring', 'expired', 'revoked'}
    assert set(old['grade_counts']) >= {'A+', 'A', 'B', 'C', 'D'}
    for key in sorted(set(old) | set(new)):
        assert new.get(key) == old.get(key), key
    assert build_pdf(formatters.collect_report_data(where, ca_where)).startswith(b'%PDF')


def test_an_empty_park(app, frozen):
    where, ca_where = (Certificate.id < 0,), (CA.id < 0,)
    with app.app_context():
        old = _comparable(report_old_code.collect_report_data(where, ca_where))
        new = _comparable(formatters.collect_report_data(where, ca_where))
        assert new == old and old['total_certs'] == 0 and old['category_scores'] == {}


@pytest.mark.parametrize('report_type', sorted(ReportService.REPORT_TYPES))
@pytest.mark.parametrize('fmt', ['csv', 'json'])
def test_the_exported_bytes_are_unchanged(park, report_type, fmt):
    where, ca_where = park
    params = {'format': fmt, 'days': 400 if report_type != 'audit_summary' else 40}
    old_content, old_summary = report_old_code.content(report_type, params, where, ca_where)
    db.session.remove()
    new = ReportService.generate_report(report_type, dict(params), where=where, ca_where=ca_where)
    assert new['summary'] == old_summary
    assert new['content'] == old_content
    if report_type == 'certificate_inventory':
        assert new['summary']['total'] >= 270


def _of_one_authority(park):
    """The scope of a caller limited to the first authority, and a park that has rows of every sort
    on both sides of it."""
    where, ca_where = park
    ca = CA.query.filter(*ca_where).order_by(CA.id).first()
    return (*where, Certificate.caref == ca.refid), (*ca_where, CA.id == ca.id)


def test_the_pdf_data_of_a_limited_caller_is_unchanged(park):
    where, ca_where = _of_one_authority(park)
    for sort in range(8):  # each undescribed sort is in the scope and outside it
        named = Certificate.descr.like(f'{report_dataset.PREFIX}%-odd-%-{sort}')
        assert 0 < Certificate.query.filter(named, *where).count() < Certificate.query.filter(named).count()
    old = _comparable(report_old_code.collect_report_data(where, ca_where))
    db.session.remove()
    new = _comparable(formatters.collect_report_data(where, ca_where))
    for key in sorted(set(old) | set(new)):
        assert new.get(key) == old.get(key), key


@pytest.mark.parametrize('report_type', sorted(ReportService.CERTIFICATE_REPORTS))
@pytest.mark.parametrize('every_ca', [False, True])  # certificates narrower than the CAs, or alike
def test_the_exports_of_a_limited_caller_are_unchanged(park, report_type, every_ca):
    where, ca_where = _of_one_authority(park)
    ca_where = park[1] if every_ca else ca_where
    for fmt in ('csv', 'json'):
        params = {'format': fmt, 'days': 400}
        old_content, old_summary = report_old_code.content(report_type, params, where, ca_where)
        db.session.remove()
        new = ReportService.generate_report(report_type, dict(params), where=where, ca_where=ca_where)
        assert (new['summary'], new['content']) == (old_summary, old_content)


def test_the_reason_filter_and_an_empty_export(park):
    where, ca_where = park
    for extra, w in (({'reason': 'superseded'}, where), ({}, (Certificate.id < 0,))):
        for fmt in ('csv', 'json'):
            params = {'format': fmt, 'days': 100, **extra}
            old_content, _ = report_old_code.content('revoked_certificates', params, w, ca_where)
            new = ReportService.generate_report('revoked_certificates', dict(params), where=w, ca_where=ca_where)
            assert new['content'] == old_content
            old_content, _ = report_old_code.content('certificate_inventory', params, w, ca_where)
            new = ReportService.generate_report('certificate_inventory', dict(params), where=w,
                                                ca_where=ca_where)
            assert new['content'] == old_content


@pytest.mark.parametrize('size', [7, 2000])
def test_the_pdf_figures_agree_when_rows_go_while_they_are_read(park, monkeypatch, size):
    where, ca_where = park
    monkeypatch.setattr(formatters, 'SLICE', size)

    def remove_some():
        """A described row, an undescribed one and the next to expire, at each pause."""
        mine = Certificate.query.filter(*where, Certificate.version_of_id.is_(None))
        for query in (mine.filter(Certificate.descr.notlike('%-odd-%')).order_by(Certificate.id),
                      mine.filter(Certificate.descr.like('%-odd-%')).order_by(Certificate.id),
                      mine.filter(Certificate.valid_to > NOW).order_by(Certificate.valid_to)):
            row = query.first()
            if row is not None:
                db.session.delete(row)
        db.session.add(AuditLog(action='login_failed', timestamp=utc_now() - timedelta(days=1), details='eqr'))
        db.session.commit()
    monkeypatch.setattr(formatters, 'give_turn', remove_some)
    data = formatters.collect_report_data(where, ca_where)
    total = data['total_certs']
    assert total == sum(data['status_counts'].values()) == sum(data['grade_counts'].values())
    assert {c['count'] for c in data['category_scores'].values()} == {total}
    assert sum(data['source_counts'].values()) == total
    assert len(data['expiring_30']) == min(20, data['expiring_30_count'])
    assert data['expiring_7_count'] <= data['expiring_30_count'] <= data['status_counts']['expiring']
    assert data['total_audit_events'] == sum(data['daily_activity'].values())
    assert data['total_audit_events'] >= data['failed_logins'] == data['action_counts'].get('login_failed', 0)


def test_the_pdf_data_read_in_many_ranges_is_unchanged(park, monkeypatch):
    where, ca_where = park
    monkeypatch.setattr(formatters, 'SLICE', 7)
    old = _comparable(report_old_code.collect_report_data(where, ca_where))
    db.session.remove()
    new = _comparable(formatters.collect_report_data(where, ca_where))
    for key in sorted(set(old) | set(new)):
        assert new.get(key) == old.get(key), key


@pytest.mark.parametrize('micro', [0, 1, 500_000, 999_499, 999_500, 999_900, 999_999])
def test_the_lifetime_is_counted_to_the_microsecond(park, micro):
    start = NOW.replace(microsecond=0) + timedelta(microseconds=micro)
    spans = [(start, start.replace(microsecond=0) + timedelta(days=2, seconds=-1, microseconds=999_900)),
             (start.replace(microsecond=0), start.replace(microsecond=0) + timedelta(days=2, microseconds=micro - 1_000_000)),
             (start, start + timedelta(days=2)), (start, start + timedelta(days=2, microseconds=-1))]
    for i, (valid_from, valid_to) in enumerate(spans):
        db.session.add(Certificate(refid=str(uuid.uuid4()), descr=f'{report_dataset.PREFIX}life-{i}',
                                   valid_from=valid_from, valid_to=valid_to))
    db.session.commit()
    counted = dict(db.session.execute(
        select(Certificate.descr, lifetime_days(db.engine.dialect.name))
        .where(Certificate.descr.like(f'{report_dataset.PREFIX}life-%'))).all())
    assert counted == {f'{report_dataset.PREFIX}life-{i}': (to - since).days for i, (since, to) in enumerate(spans)}


@pytest.mark.parametrize('report_type', ['certificate_inventory', 'expiring_certificates', 'revoked_certificates'])
@pytest.mark.parametrize('change', ['leaves the scope', 'stops matching'])
def test_a_row_changed_between_two_slices_is_not_reported(park, monkeypatch, report_type, change):
    where, ca_where = _of_one_authority(park)
    monkeypatch.setattr(report_service, 'SLICE', 5)
    params = {'format': 'json', 'days': 400}

    def ids():
        content = ReportService.generate_report(report_type, dict(params), where=where, ca_where=ca_where)['content']
        return [item['id'] for item in json.loads(content)['items']]
    before = ids()
    assert len(before) > 5  # more than one slice
    changed = before[-1]  # its slice is still to be read
    if change == 'leaves the scope':
        values = {'caref': None}
    elif report_type == 'certificate_inventory':
        values = {'version_of_id': before[0]}
    elif report_type == 'expiring_certificates':
        values = {'revoked': True}
    else:
        values = {'revoked': False}
    done = []

    def move():
        if not done:
            done.append(True)
            db.session.execute(update(Certificate.__table__).where(Certificate.id == changed).values(**values))
            db.session.commit()
    monkeypatch.setattr(report_service, 'give_turn', move)
    assert ids() == before[:-1]
