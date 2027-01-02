"""A report never holds the single worker at 20,000 certificates. Each report's time limit sits
between what this code and the code that loaded whole tables hold it for, wide enough for a shared
core; where that gap is too thin, and for each loop over slices, the turns given are counted."""
import time
from datetime import timedelta
from types import SimpleNamespace

import gevent
import pytest
from sqlalchemy import insert

from models import Certificate, db
from services.pdf_report_service import PDFReportService
from services import report_service
from services.report_service import ReportService
from services.reporting import formatters
from tests import report_dataset
from utils import cooperative
from utils.datetime_utils import utc_now

CERTIFICATES, REQUESTS = 20_000, 1_000
# Seconds held, this code / the former one: 0.2 / 3.7 (PDF), 0.03 / 0.9 (inventory), 0.03 / 0.4 (expiring)
LIMITS = {'pdf': 1.2, 'certificate_inventory': 0.4, 'expiring_certificates': 0.2}
LIMIT = 0.5  # the reports whose code barely changed


@pytest.fixture(scope='module')
def park(app):
    pem, request = report_dataset.pems()['p256'], report_dataset.csrs()['csr_p256']
    now = utc_now()
    base = dict(caref=None, subject='CN=freeze.example', issuer='CN=Issuer', cert_type='server_cert',
                source='manual', san_dns='["freeze.example"]', created_at=now, crt=None, csr=None,
                key_algo=None, key_bits=None, sig_hash=None, valid_from=None, valid_to=None,
                revoked=False, revoked_at=None)
    rows = []
    for i in range(CERTIFICATES + REQUESTS):
        row = dict(base, refid=f'{report_dataset.PREFIX}f{i}', descr=f'{report_dataset.PREFIX}f{i}')
        if i < CERTIFICATES:
            revoked = i % 10 == 0
            row.update(crt=pem, key_algo='EC P-256', key_bits=256, sig_hash='sha256', serial_number=str(i + 1),
                       valid_from=now - timedelta(days=100), valid_to=now + timedelta(days=i % 200 - 20),
                       revoked=revoked, revoked_at=now - timedelta(days=i % 20) if revoked else None)
        else:
            row.update(csr=request, serial_number=None)
        rows.append(row)
    with app.app_context():
        for start in range(0, len(rows), 2000):
            db.session.execute(insert(Certificate.__table__), rows[start:start + 2000])
        db.session.commit()
    yield
    with app.app_context():
        report_dataset.cleanup()


def _longest_hold(call):
    ticks, done = [], []

    def tick():
        while not done:
            ticks.append(time.monotonic())
            gevent.sleep(0.005)
    ticker = gevent.spawn(tick)
    gevent.sleep(0)
    call()
    ticks.append(time.monotonic())  # what the call held to its end
    done.append(True)
    ticker.join()
    return max(b - a for a, b in zip(ticks, ticks[1:]))


REPORTS = {'pdf': lambda: PDFReportService.generate_executive_report(),
           **{f'{kind}.{fmt}': (lambda k=kind, f=fmt: ReportService.generate_report(k, {'format': f, 'days': 400}))
              for kind in ReportService.REPORT_TYPES for fmt in ('csv', 'json')}}


@pytest.mark.parametrize('name', sorted(REPORTS))
def test_the_worker_is_never_held_long(app, park, monkeypatch, name):
    # gunicorn patches time.sleep; here only the turns the report gives reach the event loop
    monkeypatch.setattr(cooperative, 'time', SimpleNamespace(monotonic=time.monotonic, sleep=gevent.sleep))
    limit = LIMITS.get(name.split('.')[0], LIMIT)
    with app.app_context():
        REPORTS[name]()  # what a first call alone pays for: imports, compiled statements
        db.session.remove()
        held = _longest_hold(REPORTS[name])
        db.session.remove()
    assert held < limit, f'{name}: {held * 1000:.0f} ms'


@pytest.mark.parametrize('name, module, least', [
    ('pdf', formatters, REQUESTS + CERTIFICATES // 2000),  # each request scored, each range of ids
    ('certificate_inventory.csv', report_service, CERTIFICATES // 100),
    ('expiring_certificates.csv', report_service, 100),
    ('revoked_certificates.csv', report_service, 15),
])
def test_a_turn_is_given_between_slices(app, park, monkeypatch, name, module, least):
    turns = []
    monkeypatch.setattr(module, 'give_turn', lambda: turns.append(True))
    if module is report_service:
        monkeypatch.setattr(module, 'SLICE', 100)
    with app.app_context():
        REPORTS[name]()
        db.session.remove()
    assert len(turns) >= least, len(turns)
