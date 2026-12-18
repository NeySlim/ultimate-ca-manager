"""The floors a restore gives the never-reused id counters are those upgrade steps 150, 183, 197
and 199 seed them with, read from a copy so a restore never imports a migration (#503).

Bounded to what each step knows: the cases are built from its own lists (references, request
keys, settings, marked groups), so the copy may name more than the step and still pass.
"""
import importlib
import json
import logging
import re

import pytest

from services.backup import id_counters
from services.backup.restore import id_floors
from services.database_admin.helpers import AUDIT_TYPES

_150 = importlib.import_module('migrations._from_2_254.150_users_id_never_reused')
_183 = importlib.import_module('migrations._from_2_254.183_ca_template_ids_never_reused')
_197 = importlib.import_module('migrations._from_2_254.197_certificate_ids_never_reused')
_199 = importlib.import_module('migrations._from_2_254.199_ssh_ids_never_reused')

COLUMN_LIMIT = 2 ** 31 - 1
SSH = tuple(_199.TABLES)
CA_TEMPLATE = tuple(_183.TABLES)
TABLES = ('users', 'certificates', *CA_TEMPLATE, *SSH)


def _step(table, scalar, rows, has_column):
    """The floor the upgrade step seeds *table* with."""
    if table == 'users':
        return _150._highest_named(scalar, rows, has_column)
    if table == 'certificates':
        return _197._highest_named(scalar, rows, has_column)
    if table in CA_TEMPLATE:
        return _183._highest_named(table, scalar, rows, has_column)
    return _199._highest_named(table, scalar, rows, has_column, warn=False)


def _step_types(table):
    if table == 'users':
        return ('user',)
    if table == 'certificates':
        return tuple(_197.AUDIT_TYPES)
    if table in CA_TEMPLATE:
        return (_183.TABLES[table][2],)
    return (_199.TABLES[table][1],)


def _references(table):
    if table == 'users':
        return _150.REFERENCES
    if table == 'certificates':
        return _197.REFERENCES
    if table in CA_TEMPLATE:
        return _183.TABLES[table][0]
    return _199.TABLES[table][0]


class Fake:
    """A database answering the queries of the floors: columns, audit, settings, approvals."""

    def __init__(self, table, columns=None, audit=(), settings=(), approvals=(), requests=(), own=(3,)):
        self.columns = {(table, 'id'): list(own), **(columns or {})}
        self.audit, self.settings = list(audit), list(settings)
        self.approvals, self.requests = list(approvals), list(requests)

    def scalar(self, query):
        m = re.fullmatch(r"SELECT MAX\((\w+)\) FROM (\w+)(?: WHERE \w+ (<=|>) (\d+))?", query.strip())
        assert m, query
        column, table, op, bound = m.groups()
        values = self.columns.get((table, column), [])
        if op == '<=':
            values = [v for v in values if v <= int(bound)]
        elif op == '>':
            values = [v for v in values if v > int(bound)]
        return max(values, default=None)

    def rows(self, query):
        if 'FROM audit_logs' in query:
            types = re.findall(r"'([^']*)'", query.split('resource_type', 1)[1])
            return [(rid,) for kind, rid in self.audit if kind in types]
        if query == "SELECT approvals FROM approval_requests":
            return [(v,) for v in self.approvals]
        if query == "SELECT request_data FROM approval_requests":
            return [(v,) for v in self.requests]
        if query == "SELECT key, value FROM system_config":
            return list(self.settings)
        m = re.fullmatch(r"SELECT value FROM system_config WHERE key = '([^']*)'", query)
        if m:
            return [(v,) for k, v in self.settings if k == m.group(1)]
        return []

    @staticmethod
    def has_column(table, column):
        return True

    def args(self):
        return self.scalar, self.rows, self.has_column


def _both(table, fake):
    """(the restore's floor, the step's floor) on the same database."""
    return id_counters.FLOORS[table](*fake.args()), _step(table, *fake.args())


@pytest.mark.parametrize('table', TABLES)
def test_the_audit_types_are_those_the_step_reads(table):
    assert tuple(AUDIT_TYPES[table]) == _step_types(table)


@pytest.mark.parametrize('table, other, column', [
    (table, other, column) for table in TABLES for other, column in _references(table)])
def test_each_column_the_step_reads_raises_the_floor(table, other, column):
    restored, step = _both(table, Fake(table, columns={(other, column): [500]}))
    assert restored == step == 500


@pytest.mark.parametrize('approvals, expected', [
    (['[{"user_id": 77}, {"user_id": true}, {"user_id": "88"}, "x"]', 'not json', None, '{"user_id": 99}'], 77),
    (['[]', ''], 3),
    # 150 keeps an approver id above the int4 range: the restore then warns at the counter limit
    (['[{"user_id": 2147483648}]'], 2147483648),
])
def test_the_user_ids_of_the_approval_lists(approvals, expected):
    assert _both('users', Fake('users', approvals=approvals)) == (expected, expected)


@pytest.mark.parametrize('table, key', [
    *((table, key) for table in CA_TEMPLATE for key in _183.TABLES[table][1]),
    *(('certificates', key) for key in _197.REQUEST_KEYS)])
def test_the_ids_of_the_pending_requests(table, key):
    requests = [json.dumps({key: 61}), json.dumps({key: '62'}), json.dumps({key: True}),
                json.dumps({key: str(COLUMN_LIMIT + 1)}), 'bad', '[]', None]
    assert _both(table, Fake(table, requests=requests)) == (62, 62)


@pytest.mark.parametrize('table, settings, expected', [
    *(('certificate_authorities', [(key, '19')], 19) for key in _183._CA_SETTING_VALUES),
    ('certificate_authorities', [('ocsp_responder_cert_23', '')], 23),
    ('certificate_authorities', [('scep_challenge_24_generated_at', 'x')], 24),
    ('certificate_authorities', [('ca_url_alias_25', None)], 25),
    ('certificate_authorities', [('scep_ca_id_x', '50'), ('ca_url_alias_x', '51')], 3),
    ('certificate_templates', [('scep_ca_id', '19'), ('ca_url_alias_25', '')], 3),
    ('certificates', [('acme_public_tls_cert_id', '31')], 31),
    ('certificates', [('ocsp_responder_cert_7', '32')], 32),
    ('certificates', [('cert_scts_33', '')], 33),
    ('certificates', [('cert_scts_x', '40'), ('acme_public_tls_cert_id', 'x')], 3),
])
def test_the_ids_the_settings_name(table, settings, expected):
    assert _both(table, Fake(table, settings=settings)) == (expected, expected)


@pytest.mark.parametrize('table, groups, expected', [
    ('ssh_cas', [{'ssh_ca_id': 44}, {'ssh_ca_id': True}, 'x'], 44),
    ('ssh_cas', [{'ssh_ca_id': 2 ** 30 + 1}], 3),
    ('ssh_certificates', [{'ids': [45, '46'], 'revoked': [[47, 48], 'x']}], 48),
    ('ssh_certificates', [{'ids': 'x', 'revoked': {'a': 1}}], 3),
    ('ssh_hosts', [{'ssh_ca_id': 44, 'ids': [45]}], 3),
])
def test_the_ids_the_marked_ssh_groups_name(table, groups, expected):
    fake = Fake(table, settings=[(_199.MARKED_KEY, json.dumps(groups)), ('other', json.dumps(groups))])
    assert id_floors.SEEDED[table](*fake.args(), AUDIT_TYPES[table]) == expected
    assert _step(table, *fake.args()) == expected


@pytest.mark.parametrize('table', TABLES)
@pytest.mark.parametrize('resource_id', [None, '', ' 12 ', '1,2,3', '١٢', '0', '2147483648',
                                         str(COLUMN_LIMIT), str(2 ** 30), str(2 ** 30 + 1)])
def test_the_ids_the_audit_entries_name(table, resource_id):
    types = AUDIT_TYPES[table]
    fake = Fake(table, own=(), audit=[(types[0], resource_id), ('elsewhere', '900')])
    assert id_floors.SEEDED[table](*fake.args(), types) == _step(table, *fake.args())


@pytest.mark.parametrize('resource_id, ids', [
    (None, []), ('', []), (' 12 ', [12]), ('1,2,3', [1, 2, 3]), ('١٢', []), ('0', []),
    ('2147483648', []), (str(COLUMN_LIMIT), [COLUMN_LIMIT]), (7, [7]), ('4, x,5', [4, 5]),
])
def test_the_one_audit_extractor(resource_id, ids):
    assert list(id_floors.ids_in_resource_id(resource_id)) == ids
    if not isinstance(resource_id, int):
        assert list(_183._ids_in_audit([(resource_id,)])) == ids


@pytest.mark.parametrize('table', SSH)
def test_an_ssh_floor_stops_at_the_limit_and_logs_nothing(table, caplog):
    other, column = _199.TABLES[table][0][0]
    fake = Fake(table, own=(3, 2 ** 30 + 9), columns={(other, column): [40, 2 ** 30 + 7]},
                audit=[(AUDIT_TYPES[table][0], str(2 ** 30 + 1)), (AUDIT_TYPES[table][0], str(2 ** 30))])
    with caplog.at_level(logging.DEBUG):
        assert id_floors.SEEDED[table](*fake.args(), AUDIT_TYPES[table]) == 2 ** 30
    assert _step(table, *fake.args()) == 2 ** 30
    assert not [r for r in caplog.records if '[199]' in r.getMessage()]


@pytest.mark.parametrize('table', [t for t in TABLES if t not in SSH])
def test_the_column_range_bounds_the_audit_ids(table):
    kind = AUDIT_TYPES[table][0]
    for value, expected in ((str(COLUMN_LIMIT), COLUMN_LIMIT), (str(COLUMN_LIMIT + 1), 3)):
        fake = Fake(table, audit=[(kind, value)])
        assert id_floors.SEEDED[table](*fake.args(), AUDIT_TYPES[table]) == _step(table, *fake.args()) == expected


def test_the_floors_import_neither_the_models_nor_the_services():
    import types
    origins = {v.__name__ if isinstance(v, types.ModuleType) else getattr(v, '__module__', None) or ''
               for v in vars(id_floors).values()}
    assert not [o for o in origins if o.split('.')[0] in ('models', 'services', 'migrations')
                and o != id_floors.__name__]


def test_the_limits_are_those_of_the_audit_ids_and_of_step_199():
    from services.backup.restore import audit_ids
    _199 = importlib.import_module('migrations._from_2_254.199_ssh_ids_never_reused')
    assert id_floors.ID_LIMIT == audit_ids.ID_LIMIT == _199.ID_LIMIT
    assert id_floors.COLUMN_LIMIT == audit_ids.COLUMN_LIMIT
