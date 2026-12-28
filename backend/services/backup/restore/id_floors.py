"""The floors upgrade steps 150, 183, 197 and 199 seed the never-reused id counters with, as a
restore replays them (#503): a restore does not read a migration file.

Each floor is `(scalar, rows, has_column, types)` -> the highest id the database still names,
*types* being the audit resource_types of the table. This module's own imports reach neither the
models nor the services.
"""
import json
import re

# Above the int4 range a PostgreSQL serial cannot take it: not an id it handed out
COLUMN_LIMIT = 2 ** 31 - 1
# Half that range (as services/backup/restore/audit_ids.py): 199 does not apply a floor above it
ID_LIMIT = 2 ** 30


def as_id(value):
    """An id a stored value names: an int, or a decimal string, in 1..COLUMN_LIMIT; else None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, str) and value.strip().isascii() and value.strip().isdigit():
        value = int(value.strip())
    return value if isinstance(value, int) and 0 < value <= COLUMN_LIMIT else None


def ids_in_resource_id(value):
    """The ids an audit resource_id names: one id, or a comma list for a bulk action."""
    for part in str(value or '').split(','):
        found = as_id(part)
        if found is not None:
            yield found


def _ids_in_audit(rows, types, has_column):
    if not types or not (has_column('audit_logs', 'resource_id') and has_column('audit_logs', 'resource_type')):
        return []
    listed = ', '.join(f"'{t}'" for t in types)
    return [i for (value,) in rows(f"SELECT resource_id FROM audit_logs WHERE resource_type IN ({listed})")
            for i in ids_in_resource_id(value)]


def _json_values(rows, query, pick):
    """What *pick* finds in each JSON value *query* returns; unreadable values are skipped."""
    for (raw,) in rows(query):
        try:
            data = json.loads(raw) if raw else None
        except (TypeError, ValueError):
            continue
        yield from pick(data)


def _ids_in_json(rows, query, pick):
    """The ids *pick* finds in each JSON value *query* returns, kept by `as_id`."""
    for value in _json_values(rows, query, pick):
        found = as_id(value)
        if found is not None:
            yield found


def _max_of(scalar, has_column, own, references):
    highest = scalar(f"SELECT MAX(id) FROM {own}") or 0
    for table, column in references:
        if has_column(table, column):
            highest = max(highest, scalar(f"SELECT MAX({column}) FROM {table}") or 0)
    return highest


def _requested(rows, has_column, keys):
    if not has_column('approval_requests', 'request_data'):
        return []
    return list(_ids_in_json(rows, "SELECT request_data FROM approval_requests",
                             lambda d: [d.get(k) for k in keys] if isinstance(d, dict) else []))


def _in_settings(rows, has_column, key_names, value_named):
    """Ids a setting names in its key (*key_names*, group 1) or in its value (*value_named*)."""
    if not has_column('system_config', 'key'):
        return []
    found = []
    for key, value in rows("SELECT key, value FROM system_config"):
        named = key_names.fullmatch(key or '')
        found.append(as_id(named.group(1)) if named else as_id(value) if value_named(key or '') else None)
    return [i for i in found if i is not None]


# --- 150: users ---------------------------------------------------------------
USER_REFERENCES = (
    ('user_sessions', 'user_id'), ('api_keys', 'user_id'), ('auth_certificates', 'user_id'),
    ('webauthn_credentials', 'user_id'), ('webauthn_challenges', 'user_id'),
    ('group_members', 'user_id'), ('pro_sso_sessions', 'user_id'),
    ('approval_requests', 'requester_id'), ('hsm_providers', 'created_by'),
    ('acme_eab_credentials', 'created_by_user_id'), ('acme_eab_credentials', 'revoked_by_user_id'),
    ('acme_dns_update_keys', 'created_by_user_id'),
)


def _approvers(entries):
    # 150 takes any int, unbounded, and never a decimal string
    for entry in entries if isinstance(entries, list) else []:
        value = entry.get('user_id') if isinstance(entry, dict) else None
        if isinstance(value, int) and not isinstance(value, bool):
            yield value


def users_floor(scalar, rows, has_column, types):
    highest = _max_of(scalar, has_column, 'users', USER_REFERENCES)
    if has_column('approval_requests', 'approvals'):
        highest = max([highest, *_json_values(rows, "SELECT approvals FROM approval_requests", _approvers)])
    return int(max([highest, *_ids_in_audit(rows, types, has_column)]))


# --- 183: authorities and templates -------------------------------------------
CA_TEMPLATE_TABLES = {
    'certificate_authorities': (
        (('ocsp_responses', 'ca_id'), ('certificate_policies', 'ca_id'), ('acme_domains', 'issuing_ca_id'),
         ('acme_local_domains', 'issuing_ca_id'), ('ca_cross_certificates', 'ca_id'),
         ('est_signer_certs', 'ca_id'), ('ca_previous_certificates', 'ca_id'), ('ca_template_pins', 'ca_id'),
         ('crl_metadata', 'ca_id'), ('crl_deploy_bindings', 'ca_id')),
        ('ca_id', 'target_ca_id')),
    'certificate_templates': (
        (('certificate_policies', 'template_id'), ('certificates', 'template_id'),
         ('ca_template_pins', 'template_id'), ('windows_profile_templates', 'template_id'),
         ('scep_profiles', 'template_id')),
        ('template_id',)),
}
# Settings naming a CA by its number, in the value or in the key (services/backup/manifest.py)
CA_SETTING_VALUES = ('scep_ca_id', 'acme.issuing_ca_id')
CA_SETTING_KEY = re.compile(r'(?:ocsp_responder_cert|scep_challenge|ca_url_alias)_(\d+)(?:_generated_at)?')


def ca_template_floor(table, scalar, rows, has_column, types):
    references, keys = CA_TEMPLATE_TABLES[table]
    named = [_max_of(scalar, has_column, table, references), *_requested(rows, has_column, keys)]
    if table == 'certificate_authorities':
        named += _in_settings(rows, has_column, CA_SETTING_KEY, lambda key: key in CA_SETTING_VALUES)
    return int(max([*named, *_ids_in_audit(rows, types, has_column)]))


# --- 197: certificates --------------------------------------------------------
CERTIFICATE_REFERENCES = (
    ('certificates', 'related_certificate_id'), ('certificates', 'version_of_id'), ('acme_orders', 'certificate_id'),
    ('acme_client_orders', 'certificate_id'), ('acme_client_orders', 'source_certificate_id'),
    ('msca_requests', 'cert_id'), ('msca_requests', 'csr_id'), ('est_signer_certs', 'certificate_id'),
    ('scep_ra_certs', 'certificate_id'), ('discovered_certificates', 'ucm_certificate_id'),
    ('deploy_bindings', 'certificate_id'), ('deploy_bindings', 'attention_successor_id'),
    ('approval_requests', 'certificate_id'), ('revoked_serials', 'certificate_id'),
    ('key_recovery_requests', 'cert_id'),
)
CERTIFICATE_REQUEST_KEYS = ('certificate_id', 'csr_id')
CERTIFICATE_SETTING_VALUE = re.compile(r'acme_public_tls_cert_id|ocsp_responder_cert_\d+')
CERTIFICATE_SETTING_KEY = re.compile(r'cert_scts_(\d+)')


def certificates_floor(scalar, rows, has_column, types):
    named = [_max_of(scalar, has_column, 'certificates', CERTIFICATE_REFERENCES),
             *_requested(rows, has_column, CERTIFICATE_REQUEST_KEYS),
             *_in_settings(rows, has_column, CERTIFICATE_SETTING_KEY,
                           lambda key: CERTIFICATE_SETTING_VALUE.fullmatch(key) is not None)]
    return int(max([*named, *_ids_in_audit(rows, types, has_column)]))


# --- 199: SSH CAs, certificates and hosts -------------------------------------
SSH_TABLES = {
    'ssh_cas': (('ssh_certificates', 'ssh_ca_id'), ('ssh_krls', 'ssh_ca_id'),
                ('ssh_revocation_tombstones', 'ssh_ca_id'), ('ssh_hosts', 'ssh_ca_id'),
                ('ssh_host_enrollment_tokens', 'ssh_ca_id')),
    'ssh_certificates': (('ssh_hosts', 'certificate_id'),),
    'ssh_hosts': (('ssh_host_enrollment_tokens', 'used_by_host_id'),),
}
# The groups step 168 left for the next start to report (utils/ssh_serials.py MARKED_KEY)
SSH_MARKED_KEY = 'ssh_serial_duplicates_marked'


def _marked(table):
    """The ids of *table* a stored duplicate group names: the CA of a group, or its certificates."""
    def pick(groups):
        for entry in groups if isinstance(groups, list) else []:
            if not isinstance(entry, dict):
                continue
            if table == 'ssh_cas':
                yield entry.get('ssh_ca_id')
            elif table == 'ssh_certificates':
                ids, pairs = entry.get('ids'), entry.get('revoked')
                yield from ids if isinstance(ids, list) else []
                for pair in pairs if isinstance(pairs, list) else []:
                    yield from pair if isinstance(pair, list) else []
    return pick


def ssh_floor(table, scalar, rows, has_column, types):
    """199's floor, up to ID_LIMIT: an id beyond it is left to the restore's own report, unlogged."""
    named = [scalar(f"SELECT MAX({column}) FROM {other} WHERE {column} <= {ID_LIMIT}") or 0
             for other, column in ((table, 'id'), *SSH_TABLES[table]) if has_column(other, column)]
    named += _ids_in_audit(rows, types, has_column)
    if has_column('system_config', 'key'):
        named += _ids_in_json(rows, f"SELECT value FROM system_config WHERE key = '{SSH_MARKED_KEY}'",
                              _marked(table))
    return int(max((i for i in named if i <= ID_LIMIT), default=0))


def audit_floor(table, scalar, rows, has_column, types):
    """The highest id of the table, and the ids its audit entries name."""
    return int(max([scalar(f"SELECT MAX(id) FROM {table}") or 0, *_ids_in_audit(rows, types, has_column)]))


def _bound(floor, table):
    return lambda scalar, rows, has_column, types: floor(table, scalar, rows, has_column, types)


# The floor each upgrade step seeds its tables with. Not 208's: a restore raises the counter of the
# ACME CA accounts past the archived audit entries only (id_counters.raise_past_archived_audit)
SEEDED = {
    'users': users_floor,
    'certificates': certificates_floor,
    **{table: _bound(ca_template_floor, table) for table in CA_TEMPLATE_TABLES},
    **{table: _bound(ssh_floor, table) for table in SSH_TABLES},
}
