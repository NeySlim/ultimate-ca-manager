"""A definitive revocation known here outlives a restore, whatever the archive says of it.

An archive is older than what it is restored over: a certificate revoked since would come back valid,
and the next CRL would drop an entry relying parties have already seen (RFC 5280 §3.3). Before a
replacing restore removes anything, each final revocation under an authority that stays becomes a
record that stays. A suspension follows the archive.
"""
import logging
from typing import Any, Dict, List, Optional

from models import CA, Certificate, RevokedSerial, db
from models.ca_cross_certificate import CACrossCertificate
from models.ca_previous_certificate import CAPreviousCertificate
from models.revoked_serial import NO_KNOWN_EXPIRY

logger = logging.getLogger(__name__)

SHOWN = 5


def _archived_final(backup_data) -> set:
    """``(CA refid, serial column)`` of the final revocations the archive carries."""
    from services.crl.content import is_final
    from utils.serial_format import canonical_serial
    return {(row.get('caref'), canonical_serial(row.get('serial_number')))
            for row in backup_data.get('revoked_serials') or []
            if row.get('caref') and row.get('serial_number') and is_final(row.get('revoke_reason'))}


def keep_final_revocations(backup_data, replacement=None) -> Dict[str, Any]:
    """Keep every final revocation of the authorities the restore keeps (*replacement*: what it removes,
    None for a merge). ``{'count', 'names'}`` of those the archive does not carry, and ``'gone'``: the
    removed authorities that held some. No commit."""
    from services.crl.content import known_final_revocations
    from services.crl.kept import keep_revocations
    from services.crl.missing import describe
    from utils.serial_format import canonical_serial
    archived = _archived_final(backup_data)
    doomed = replacement.doomed.get('certificate_authorities', set()) if replacement is not None else set()
    leaving = {refid for (refid,) in db.session.query(CA.refid).filter(CA.id.in_(doomed))} if doomed else set()
    count, names, gone, staying = 0, [], [], []
    _relink_revoked_ca_certificates()
    issuers = _issuers_with_revocations()
    for ca in CA.query.filter(CA.crt.isnot(None), CA.crt != '').order_by(CA.id).all():
        if ca.refid not in issuers:
            continue
        known = known_final_revocations(ca, refids=[ca.refid])
        if ca.id in doomed:
            if known:
                keep_revocations(ca, leaving=leaving)
                gone.append({'ca': ca.descr, 'count': len(known)})
            continue
        staying.append(ca.refid)
        if not known:
            continue
        recorded = {serial for (serial,) in _final_records(ca.refid).with_entities(RevokedSerial.serial_number)}
        for one in known:
            column = canonical_serial(one.serial)
            if one.caref == ca.refid and column not in recorded:
                _record(ca.refid, column, one)
        since = [one for one in known if (ca.refid, canonical_serial(one.serial)) not in archived]
        count += len(since)
        names += [_named(ca, item) for item in describe(ca, since[:max(0, SHOWN - len(names))])]
    db.session.flush()
    if replacement is not None:
        _spare_records(replacement, staying)
    return {'count': count, 'names': names, 'gone': gone}


def _relink_revoked_ca_certificates() -> None:
    """A revoked cross or replaced certificate whose issuer was deleted then imported again names it anew."""
    from services.ca.cross_certs import issuer_of
    known = db.session.query(CA.refid)
    for model in (CACrossCertificate, CAPreviousCertificate):
        for row in model.query.filter(model.revoked.is_(True), db.or_(
                model.issuer_caref.is_(None), model.issuer_caref.notin_(known))).order_by(model.id):
            issuer_of(row, store=True)


def _issuers_with_revocations() -> set:
    """The refids under which something is revoked, one statement per table: most authorities have nothing."""
    return {refid for column, revoked in (
        (RevokedSerial.caref, RevokedSerial.id.isnot(None)),
        (Certificate.caref, Certificate.revoked.is_(True)), (CA.caref, CA.revoked.is_(True)),
        *((model.issuer_caref, model.revoked.is_(True)) for model in (CACrossCertificate, CAPreviousCertificate)))
        for (refid,) in db.session.query(column).filter(revoked).distinct() if refid}


def _final_records(refid):
    from sqlalchemy import func
    from services.crl.content import NOT_FINAL
    return RevokedSerial.query.filter(RevokedSerial.caref == refid,
                                      ~func.coalesce(RevokedSerial.revoke_reason, 'unspecified').in_(NOT_FINAL))


def _record(refid, column, known) -> None:
    """The record a row revoked without one gets, over a suspension if the serial has one."""
    row = RevokedSerial.query.filter_by(caref=refid, serial_number=column).order_by(RevokedSerial.id).first()
    if row is None:
        row = RevokedSerial(caref=refid, serial_number=column, published=None)
        db.session.add(row)
    row.revoked_at, row.revoke_reason = known.revoked_at, known.reason
    row.invalidity_at, row.valid_to = known.invalidity_at, known.valid_to or NO_KNOWN_EXPIRY


def _named(ca, item) -> str:
    what = item['name'] or 'certificate not held in UCM'
    return f"{what} (CA {ca.descr}, serial {item['serial_number']}, revoked {(item['revoked_at'] or '')[:10]})"


def _spare_records(replacement, refids) -> None:
    """The final records of the authorities that stay leave the rows the replacement removes."""
    if not replacement.doomed.get('revoked_serials'):
        return
    _spare(replacement, 'revoked_serials', {
        row_id for refid in refids for (row_id,) in _final_records(refid).with_entities(RevokedSerial.id)})


def _spare(replacement, section, spared) -> None:
    ids = replacement.doomed.get(section)
    if ids is None:
        return
    ids -= spared
    if not ids:
        del replacement.doomed[section]
        replacement.order = [name for name in replacement.order if name != section]


def align_restored_cas(backup_data) -> List[Dict[str, Any]]:
    """The authorities the archive brings back unrevoked though their issuer's record revokes them take
    the revocation; returns their audit entries, logged after the commit."""
    from models.ca import clear_request_caches
    from services.ca.ca_operations import CAOperationsMixin
    refids = {row.get('refid') for row in backup_data.get('certificate_authorities') or []}
    if not refids:
        return []
    clear_request_caches()
    entries = []
    for ca in CA.query.filter(CA.revoked.isnot(True), CA.crt != '').order_by(CA.id).all():
        if ca.refid in refids and CAOperationsMixin.apply_persisted_revocation(ca):
            entries.append(dict(
                action='ca_revoked', resource_type='ca', resource_id=str(ca.id), resource_name=ca.descr,
                details=f'Revoked CA: {ca.descr} - Reason: {ca.revoke_reason or "unspecified"} '
                        '(origin: recorded revocation, kept by the restore)'))
    clear_request_caches()
    return entries


def kept_line(kept: Optional[Dict[str, Any]]) -> str:
    """One sentence on the revocations a restore kept over its archive, '' when none."""
    if not kept or not kept.get('count'):
        return ''
    count, names = kept['count'], kept.get('names') or []
    more = f' and {count - len(names)} more' if count > len(names) else ''
    return f"{count} revocation(s) the backup does not carry were kept: {'; '.join(names)}{more}"


def gone_line(kept: Optional[Dict[str, Any]]) -> str:
    """One sentence on the authorities removed whose revocations are kept for their return, '' when none."""
    gone = (kept or {}).get('gone') or []
    if not gone:
        return ''
    listed = '; '.join(f"{one['ca']} ({one['count']})" for one in gone[:SHOWN])
    more = f' and {len(gone) - SHOWN} more' if len(gone) > SHOWN else ''
    return ('CAs removed by the restore, their revocations kept in case the CA comes back: '
            f'{listed}{more}')


def report_lines(results: Dict[str, Any]) -> List[str]:
    """What a restore says of the revocations and certificates it kept over its archive, a sentence each."""
    results = results or {}
    kept, ssh = results.get('kept_revocations'), results.get('kept_ssh_revocations') or {}
    lines = [kept_line(kept), gone_line(kept)]
    for entries, said in (
            (ssh.get('kept'), '{} SSH revocation(s) the backup does not carry were kept in the KRL: '),
            (ssh.get('gone'), '{} SSH CA(s) removed by the restore, with their KRL: '),
            (results.get('kept_certificates'), '{} certificate(s) or key(s) held here were kept over the backup: '),
            (results.get('planned_revocations'), '{} planned revocation(s) put back by the restore: ')):
        if entries:
            more = f' and {len(entries) - SHOWN} more' if len(entries) > SHOWN else ''
            lines.append(said.format(len(entries)) + '; '.join(entries[:SHOWN]) + more)
    return [line for line in lines if line]


def keep_ssh_revocations(backup_data, replacement=None) -> Dict[str, List[str]]:
    """The KRL loses no line of an SSH CA that stays: a revoked certificate the replacement removes leaves
    a tombstone, and the tombstones here stay. A revoked row the archive carries is ``KEPT_STATES``'s.
    ``{'kept': names the archive does not carry as revoked, 'gone': SSH CAs removed}``. No commit."""
    from models.ssh import SSHCertificate, SSHCertificateAuthority, SSHRevocationTombstone
    from services.ssh_cert.management import tombstone_of
    from utils.datetime_utils import utc_now
    kept, gone = [], []
    if not isinstance(backup_data.get('ssh_certificates'), list):
        return {'kept': kept, 'gone': gone}
    doomed = replacement.doomed if replacement is not None else {}
    removed_cas = doomed.get('ssh_cas', set())
    archived = {row.get('refid') for row in backup_data['ssh_certificates'] if row.get('revoked')}
    archived |= {row.get('refid') for row in backup_data.get('ssh_revocation_tombstones') or []}
    names = {ca_id: descr for ca_id, descr in db.session.query(SSHCertificateAuthority.id, SSHCertificateAuthority.descr)}
    lost: Dict[int, int] = {}
    stones, spared = [], set()
    for row in [*SSHCertificate.query.filter(SSHCertificate.revoked.is_(True), SSHCertificate.valid_to > utc_now())
                .order_by(SSHCertificate.id), *SSHRevocationTombstone.query.order_by(SSHRevocationTombstone.id)]:
        if row.ssh_ca_id in removed_cas:
            lost[row.ssh_ca_id] = lost.get(row.ssh_ca_id, 0) + 1
            continue
        if isinstance(row, SSHRevocationTombstone):
            spared.add(row.id)
        elif row.id in doomed.get('ssh_certificates', ()):
            stones.append(tombstone_of(row))
        if row.refid not in archived:
            kept.append(f"{row.key_id or 'SSH certificate'} (SSH CA {names.get(row.ssh_ca_id)}, serial {row.serial}, "
                        f"revoked {str(row.revoked_at or '')[:10]})")
    db.session.add_all(stones)
    db.session.flush()
    if replacement is not None:
        _spare(replacement, 'ssh_revocation_tombstones', spared)
    gone = [f'{names.get(ca_id)} ({count})' for ca_id, count in lost.items()]
    return {'kept': kept, 'gone': gone}


def read_uploaded_crls_again() -> None:
    """After a replacement: the suspensions an uploaded CRL lists left the register with the rows removed, the
    scheduler's pass or the next CRL signed records the CRLs still served again."""
    from models.crl import CRLMetadata
    CRLMetadata.query.filter(CRLMetadata.is_external.is_(True)).update(
        {'entries_recorded': None}, synchronize_session='fetch')
