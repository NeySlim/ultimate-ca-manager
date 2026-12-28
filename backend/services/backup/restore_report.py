"""What a restore has to tell the operator, beyond that it worked.

Two facts an archive can carry are useless in a log and necessary in the
answer: a record whose stored private key is not its certificate's, which the
export records deliberately rather than refusing to be taken, and sections the
archive holds that this version does not apply.

Written once because there are two ways to ask for a restore, and each time
the two drifted apart it was the operator who lost: the same archive, restored
from one page or the other, said different things about itself.
"""
from typing import Any, Dict


# What a renamed row is, in the restore message.
_RENAMED_KIND = {'dns_providers': 'DNS provider', 'acme_client_accounts': 'ACME account',
                 'webhook_endpoints': 'webhook'}


def _listing(entries, shown=5) -> str:
    listing = '; '.join(str(entry) for entry in entries[:shown])
    if len(entries) > shown:
        listing += f' and {len(entries) - shown} more'
    return listing


def restore_audit_details(filename: str, results: Dict[str, Any]) -> str:
    """The `system_restore` audit line, with what a replacing restore removed or cancelled."""
    results = results or {}
    if not results.get('sections_carried'):
        return f'Backup carried no data section, nothing was restored: {filename}'
    details = f'Restored from backup: {filename}'
    for key, label in (('removed', 'removed'), ('cleared_dependents', 'deleted with them'),
                       ('unlinked_dependents', 'unlinked'), ('closed_dependents', 'cancelled')):
        counts = results.get(key) or {}
        if counts:
            details += f'; {label}: ' + ', '.join(
                f'{name} ({count})' for name, count in sorted(counts.items()))
    from .restore.revocations import gone_line, kept_line
    for line in (kept_line(results.get('kept_revocations')), gone_line(results.get('kept_revocations'))):
        if line:
            details += f'; {line}'
    return details


def with_restore_warnings(message: str, results: Dict[str, Any]) -> str:
    """`message`, followed by what the archive had to warn about.

    The joining is here rather than at each caller because the two messages
    are punctuated differently: one ends with a full stop and the other does
    not, so appending a clause that begins with one produced `again.. 1
    record(s)...` on one side and read correctly on the other.

    Only one full stop is removed, and only a full stop. Stripping every
    trailing one turned an ellipsis into a single dot, and adding one
    unconditionally gave `Did it work?.` to anything ending in a question or
    an exclamation mark. No caller writes either today; this is the joint
    every future one goes through.
    """
    message = message.rstrip()
    if message.endswith('.') and not message.endswith('..'):
        message = message[:-1]
    ends_a_sentence = message.endswith(('.', '?', '!'))

    def _clause(text: str) -> str:
        nonlocal ends_a_sentence
        joiner = ' ' if ends_a_sentence else '. '
        ends_a_sentence = False
        return joiner + text if message else text

    not_restored = (results or {}).get('sections_not_restored') or []
    if not_restored:
        # The archive carries more than this version applies; saying so is
        # the difference between a restore and a restore that looked fine.
        # Bounded like the list below it: an archive from a much newer
        # version can name every section it has.
        shown = not_restored[:5]
        subject = 'a section' if len(not_restored) == 1 else 'sections'
        listing = ', '.join(shown)
        if len(not_restored) > len(shown):
            listing += f' and {len(not_restored) - len(shown)} more'
        message += _clause(f'The archive also holds {subject} this version '
                           f'does not restore: {listing}')

    mismatches = (results or {}).get('key_mismatches') or []
    if mismatches:
        # Recorded when the archive was written. An authority whose key is
        # not its certificate's signs certificates nobody can verify, and the
        # operator has to hear it now rather than from the first client that
        # refuses the chain.
        shown = mismatches[:5]
        record = 'record' if len(mismatches) == 1 else 'records'
        carries = 'carries' if len(mismatches) == 1 else 'carry'
        listing = ', '.join(shown)
        if len(mismatches) > len(shown):
            listing += f' and {len(mismatches) - len(shown)} more'
        message += _clause(
            f'{len(mismatches)} {record} {carries} a private key that is not '
            f"their certificate's and cannot sign: {listing}")

    fallbacks = (results or {}).get('chain_variant_fallbacks') or []
    if fallbacks:
        bindings, were = ('binding', 'was') if len(fallbacks) == 1 else ('bindings', 'were')
        message += _clause(
            f'{len(fallbacks)} deploy {bindings} pinned to a cross-certificate '
            f'absent from this installation {were} reset to the automatic chain')

    from .restore.revocations import gone_line, kept_line
    kept = (results or {}).get('kept_revocations')
    for line in (kept_line(kept), gone_line(kept)):
        if line:
            message += _clause(line)

    renamed = (results or {}).get('renamed') or []
    if renamed:
        shown = [f"{_RENAMED_KIND.get(entry['section'], entry['section'])} "
                 f"{entry['from']} as {entry['to']}" for entry in renamed[:5]]
        listing = ', '.join(shown)
        if len(renamed) > len(shown):
            listing += f' and {len(renamed) - len(shown)} more'
        rows, were = ('row', 'was') if len(renamed) == 1 else ('rows', 'were')
        message += _clause(f'{len(renamed)} {rows} {were} restored under another '
                           f'name: {listing}')

    cleared = (results or {}).get('cleared_dependents') or {}
    if cleared:
        message += _clause('Rows that depended on a removed row were deleted: '
                           + _listing([f'{name} ({count})' for name, count in sorted(cleared.items())]))

    closed = (results or {}).get('closed_dependents') or {}
    if closed:
        message += _clause('Open requests on a removed row were cancelled: '
                           + _listing([f'{name} ({count})' for name, count in sorted(closed.items())]))

    unlinked = (results or {}).get('unlinked_dependents') or {}
    if unlinked:
        message += _clause('Rows the archive does not carry lost their link to a removed row: '
                           + _listing([f'{name} ({count})' for name, count in sorted(unlinked.items())]))

    invalidated = (results or {}).get('invalidated') or {}
    if invalidated.get('crls_not_regenerated'):
        message += _clause('The CRLs were not regenerated after the restore: '
                           'the ones served may list the revocations of the replaced instance')
    unsigned = invalidated.get('crls_failed') or []
    if unsigned:
        message += _clause('No new CRL could be signed after the restore for: ' + _listing(unsigned))
    delta_unsigned = invalidated.get('crls_delta_failed') or []
    if delta_unsigned:
        message += _clause('The CRL was signed but its delta CRL was not, after the restore, for: '
                           + _listing(delta_unsigned))

    warnings = (results or {}).get('warnings') or []
    if warnings:
        message += _clause('The archive also warned: ' + _listing(warnings))

    left_out = (results or {}).get('left_out') or []
    if left_out:
        rows, were = ('row', 'was') if len(left_out) == 1 else ('rows', 'were')
        message += _clause(f'{len(left_out)} {rows} of an older archive {were} left out: '
                           + _listing(left_out))

    dropped = (results or {}).get('dropped_secrets') or []
    if dropped:
        message += _clause('Secrets encrypted under another installation\'s key were '
                           'left out, enter them again: ' + _listing(dropped))

    if (results or {}).get('admin_allowlist_cleared'):
        message += _clause('The admin access allowlist from the archive would '
                           'have locked out this session and was cleared; set '
                           'it again in Settings > Security')

    if not message:
        return message
    return message if message.endswith(('.', '?', '!')) else message + '.'


def restore_info_lines(results: Dict[str, Any]) -> list:
    """The facts of a restore that ask nothing of the operator, one line per element."""
    results = results or {}
    lines = [f"Restored under another name: {_RENAMED_KIND.get(e['section'], e['section'])} "
             f"{e['from']} as {e['to']}" for e in results.get('renamed') or []]
    from .restore.revocations import gone_line, kept_line
    kept = results.get('kept_revocations')
    lines += [line for line in (kept_line(kept), gone_line(kept)) if line]
    for key, label in (('cleared_dependents', 'Deleted with a removed row'),
                       ('closed_dependents', 'Open requests cancelled on a removed row'),
                       ('unlinked_dependents', 'Lost their link to a removed row')):
        lines += [f'{label}: {name} ({count})'
                  for name, count in sorted((results.get(key) or {}).items())]
    lines += [f'Archive warning: {w}' for w in results.get('warnings') or []]
    lines += [f'Left out of an older archive: {row}' for row in results.get('left_out') or []]
    return lines


def restore_todo_lines(results: Dict[str, Any]) -> list:
    """What a restore left to the operator, one line per element (the screen's "to do" list).

    The same facts as `with_restore_warnings`, unabridged: the sentence is
    for a toast, this is for a report that stays open.
    """
    results = results or {}
    lines = []
    lines += [f'Section not restored by this version: {name}'
              for name in results.get('sections_not_restored') or []]
    lines += [f"Private key is not its certificate's and cannot sign: {name}"
              for name in results.get('key_mismatches') or []]
    lines += [f'Deploy binding of {name} was pinned to a cross-certificate absent here and now '
              'deploys the automatic chain: choose its chain again in the certificate\'s deployments'
              for name in results.get('chain_variant_fallbacks') or []]
    invalidated = results.get('invalidated') or {}
    if invalidated.get('crls_not_regenerated'):
        lines.append('The CRLs were not regenerated: the ones served may list the '
                     'revocations of the replaced instance')
    lines += [f'No new CRL could be signed for: {name}'
              for name in invalidated.get('crls_failed') or []]
    lines += [f'The CRL was signed but its delta CRL was not, for: {name}'
              for name in invalidated.get('crls_delta_failed') or []]
    lines += [f"Secret encrypted under another installation's key, enter it again: {name}"
              for name in results.get('dropped_secrets') or []]
    if results.get('admin_allowlist_cleared'):
        lines.append('The admin access allowlist from the archive would have locked out '
                     'this session and was cleared; set it again in Settings > Security')
    return lines + restore_info_lines(results)


def safe_restore_audit_details(filename: str, results: Dict[str, Any]) -> str:
    """`restore_audit_details`, or a fixed line when it cannot be built: a committed restore is always audited."""
    try:
        return restore_audit_details(filename, results)
    except Exception:
        return 'Restored from backup'
