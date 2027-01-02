"""What a report reads: the PDF counts in the database, so its statements and rows do not grow with
the park, and no report loads a private key or a certificate's PEM."""
from datetime import timedelta

import pytest
from sqlalchemy import event

from models import CA, AuditLog, Certificate, db
from services.report_service import ReportService
from services.reporting.formatters import collect_report_data
from tests import report_dataset
from utils.datetime_utils import utc_now

# Never in a result of a report; a CA certificate is read, for its key type and whether it is a root
SECRET = {'crt', 'csr', 'prv', 'certificates_crt', 'certificates_csr', 'certificates_prv',
          'certificate_authorities_prv'}


@pytest.fixture(scope='module')
def pem():
    return report_dataset.pems()['p256']


def _add(pem, refid, copies):
    """*copies* of thirty kinds of certificate, the same kinds whatever the number."""
    now = utc_now().replace(microsecond=0)
    for copy in range(copies):
        for kind in range(30):
            row = Certificate(
                refid=f'{report_dataset.PREFIX}{copy}-{kind}', descr=f'{report_dataset.PREFIX}{kind}',
                caref=refid, source=('manual', 'acme', None)[kind % 3], revoked=kind == 29,
                valid_from=now - timedelta(days=100), valid_to=now + timedelta(days=kind - 3, hours=1))
            row.crt = pem
            row.serial_number = str(copy * 100 + kind + 1)
            db.session.add(row)
    db.session.commit()


@pytest.fixture
def park(app, pem):
    with app.app_context():
        report_dataset.cleanup()
        refid = report_dataset.add_authorities()[0].refid
        db.session.commit()
        try:
            yield lambda copies: _add(pem, refid, copies)
        finally:
            db.session.rollback()
            report_dataset.cleanup()


def _reads(call):
    """``[(columns, rows)]`` of the SELECT statements *call* runs."""
    seen = []

    def note(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().upper().startswith(('SELECT', 'WITH')):
            seen.append((statement, parameters))
    db.session.remove()
    event.listen(db.engine, 'before_cursor_execute', note)
    try:
        call()
    finally:
        event.remove(db.engine, 'before_cursor_execute', note)
    out = []
    with db.engine.connect() as conn:
        for statement, parameters in seen:
            result = conn.exec_driver_sql(statement, parameters)
            out.append((tuple(result.keys()), len(result.fetchall())))
    db.session.remove()
    return out


def _scope():
    return ((Certificate.descr.like(f'{report_dataset.PREFIX}%'),),
            (CA.descr.like(f'{report_dataset.PREFIX}%'),))


def test_the_pdf_reads_as_much_whatever_the_park(park):
    where, ca_where = _scope()
    data = lambda: collect_report_data(where, ca_where)  # noqa: E731
    park(25)  # more copies of a kind than the twenty rows listed one by one
    small = _reads(data)
    assert data()['expiring_30_count'] > 20
    Certificate.query.filter(Certificate.descr.like(f'{report_dataset.PREFIX}%')).delete(synchronize_session=False)
    db.session.commit()
    park(40)
    assert data()['total_certs'] == 1200
    large = _reads(data)
    assert [rows for _, rows in large] == [rows for _, rows in small]
    # The audit figures ('part') grow with the journal other tests leave, not with the park: tested below
    assert sum(rows for columns, rows in large if 'part' not in columns) < 100


def test_the_pdf_loads_no_key_and_no_certificate(park):
    where, ca_where = _scope()
    park(1)
    columns = {name for names, _ in _reads(lambda: collect_report_data(where, ca_where)) for name in names}
    assert not columns & SECRET, columns & SECRET


@pytest.mark.parametrize('report_type', sorted(ReportService.REPORT_TYPES))
@pytest.mark.parametrize('fmt', ['csv', 'json'])
def test_no_report_loads_a_key_or_a_certificate(park, report_type, fmt):
    where, ca_where = _scope()
    park(1)
    found = _reads(lambda: ReportService.generate_report(report_type, {'format': fmt, 'days': 400},
                                                         where=where, ca_where=ca_where))
    columns = {name for names, _ in found for name in names}
    assert found and not columns & SECRET, columns & SECRET


def test_the_audit_figures_do_not_multiply_users_by_actions_and_days(app, park):
    """The rows read for the audit grow with actions by day plus users, not with their product."""
    park(1)

    def rows():
        return next(r for columns, r in _reads(lambda: collect_report_data(*_scope())) if 'part' in columns)
    before = rows()
    now = utc_now()
    db.session.add_all(AuditLog(action=f'eqr-{a}', username=f'eqr-user-{u}', details='eqr',
                                timestamp=now - timedelta(days=d, minutes=1))
                       for a in range(5) for d in range(4) for u in range(10))
    db.session.commit()
    assert rows() - before <= 5 * 5 + 10  # a day more where the entries straddle midnight
