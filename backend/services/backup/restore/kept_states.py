"""In a merge, a row revoked here stays revoked: the archive may only revoke more. A revoked
cross-certificate stays so in a replacement too: it is an entry of its issuer's CRL. So does a
revoked SSH certificate, an entry of its CA's KRL.

X.509 certificates and CAs keep theirs in restore_core (`_kept_revocation`, with the hold
rules). Every other table restored in a merge whose rows reach a final state is here: the
state is read before the archive's columns are applied and put back after them.
"""
from typing import Any, Dict, Optional

_RECOVERY_ENDED = ('recovered', 'rejected', 'cancelled')

# section: columns of the state here kept when the archive's state outranks it (revoked > used)
_OUTRANKED = {
    'acme_eab_credentials': (lambda here, archive: here == 'used' and archive == 'revoked',
                             ('used_at', 'used_by_account_id')),
    # An approval held as expired (KEPT_STATES) yields to how the archive says the request ended
    'key_recovery_requests': (lambda here, archive: here == 'approved' and archive in _RECOVERY_ENDED, ()),
}

# section: (is the row in a final state here, columns that hold it, values that state implies)
KEPT_STATES = {
    # The KRL is rebuilt from these rows: a lifted one would leave it and sshd accept it again
    'ssh_certificates': (lambda row: bool(row.revoked),
                         ('revoked', 'revoked_at', 'revoke_reason'), {}),
    # revoke_host: renewals ended for good, the pending challenge dropped
    'ssh_hosts': (lambda row: row.revoked_at is not None, ('revoked_at',),
                  {'auto_renew': False, 'challenge': None, 'challenge_expires_at': None}),
    # cross_certs.revoke: no hold for a cross-certificate, and it is no longer served
    'ca_cross_certificates': (lambda row: bool(row.revoked),
                              ('revoked', 'revoked_at', 'revoke_reason'), {'served': False}),
    'ca_previous_certificates': (lambda row: bool(row.revoked), ('revoked', 'revoked_at', 'revoke_reason'), {}),
    'api_keys': (lambda row: row.is_active is False, ('is_active',), {}),
    'auth_certificates': (lambda row: row.enabled is False, ('enabled',), {}),
    # Disabled to stop its signatures: only an administrator opens it again
    'code_signing_profiles': (lambda row: row.enabled is False, ('enabled',), {}),
    # RFC 8555 §7.3.6: a deactivated account is never reactivated; 'revoked' is the server's
    'acme_accounts': (lambda row: row.status in ('deactivated', 'revoked'), ('status',), {}),
    # Single-use: a credential consumed here never registers a second account
    'acme_eab_credentials': (lambda row: row.status in ('used', 'revoked'),
                             ('status', 'used_at', 'used_by_account_id', 'revoked_at',
                              'revoked_by_user_id'), {}),
    # RFC 8555 §7.3.5: the CA holds the key here; the archive's may have been replaced since, for a leak
    'acme_client_accounts': (lambda row: row.holds_a_key_at_the_ca(),
                             ('account_key', 'account_key_algorithm', 'next_account_key', 'key_change_at',
                              'key_change_refused_at'), {}),
    'acme_dns_update_keys': (lambda row: row.status == 'revoked', ('status', 'revoked_at'), {}),
    # A recovered key is handed out once: an 'approved' archive row would hand it out again; an
    # approval expired here is never valid again
    'key_recovery_requests': (lambda row: row.status in _RECOVERY_ENDED or row.is_expired(),
                              ('status', 'decided_by', 'decided_by_id', 'decided_at', 'decision_note',
                               'recovered_by', 'recovered_at', 'expires_at'), {}),
    # A request decided or closed here never goes back to pending: approved again, it would issue twice.
    # request_data holds its protocol's delivered_at: lost, EST and SCEP would deliver it again
    'approval_requests': (lambda row: row.status in ('approved', 'rejected', 'expired', 'cancelled'),
                          ('status', 'resolved_at', 'approvals', 'certificate_id', 'request_data'), {}),
    # Its delivery is recorded on its approval request (request_data), kept above
    'scep_requests': (lambda row: row.status in ('approved', 'rejected'),
                      ('status', 'rejection_reason', 'approved_by', 'approved_at', 'cert_refid'), {}),
}


# Kept by a replacement as well: restore/revocations.py keeps the issuer's record or the KRL line beside them
KEPT_IN_BOTH_MODES = ('ca_cross_certificates', 'ca_previous_certificates', 'ssh_certificates')


def left_as_it_is(section_name: str, merging: bool) -> bool:
    """Sections whose rows here an archive never writes over, it only adds those missing: a line of the
    signature journal, in either mode; in a merge, the profile a signing key is bound to."""
    return section_name == 'code_signatures' or (merging and section_name == 'code_signing_profile_keys')


def superseded_here(section_name: str, row: Dict[str, Any]) -> bool:
    """Whether a restore leaves *row*, not found here, out: the link of a signing key whose secret was
    regenerated here since, which its reference still names. A replacement has removed the link here first."""
    if section_name != 'code_signing_profile_keys' or not row.get('key_reference'):
        return False
    from models.code_signing import CodeSigningProfileKey
    return CodeSigningProfileKey.query.filter_by(key_reference=row['key_reference']).first() is not None


def held_here(section_name: str, row: Any, merging: bool) -> Optional[Dict[str, Any]]:
    """The revoked state *row* holds here, to put back once the archive is applied."""
    entry = KEPT_STATES.get(section_name)
    if entry is None or row is None or not (merging or section_name in KEPT_IN_BOTH_MODES):
        return None
    revoked, columns, implied = entry
    if not revoked(row):
        return None
    return {**{column: getattr(row, column) for column in columns}, **implied}


def forget_key_dates(account: Any, row: Dict[str, Any]) -> None:
    """An ACME CA account whose keys the archive replaces: when the CA was asked for a key change, and refused
    it, is said of the keys here. Called before the archive's are written."""
    from services.acme.account_key_change import plain

    def here(name):
        try:
            return plain(getattr(account, name))
        except Exception:  # encrypted under a key this installation lost
            return ''
    if any(here(name) != (row.get(name) or None) for name in ('account_key', 'next_account_key')):
        account.key_change_at = account.key_change_refused_at = None


def put_back(section_name: str, row: Any, held: Optional[Dict[str, Any]], plan=None) -> None:
    """Write the state held here back, but for what an outranking archive state replaces.
    *plan* records the columns written: relink_references leaves them as they are."""
    rule = _OUTRANKED.get(section_name)
    if held and rule is not None and rule[0](held.get('status'), getattr(row, 'status', None)):
        held = {column: held[column] for column in rule[1]}
    for column, value in (held or {}).items():
        setattr(row, column, value)
    if held and plan is not None:
        plan.keep(section_name, row, held)
