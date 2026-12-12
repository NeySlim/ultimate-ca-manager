"""
SKI/AKI Backfill & Chain Repair Task

Phase 1: Populate missing SKI/AKI from stored PEM certificates
Phase 1b: Drop CA parent links the issuer name or the named key disproves
Phase 2: Re-chain orphan CAs via AKI→SKI matching
Phase 3: Re-chain orphan certificates via AKI→SKI matching
Phase 4: Deduplicate CAs with identical SKI and certificate (merge into best record)

Runs at startup then hourly. Phases 2-4 handle late imports
(e.g., CA imported after its child certificates).
"""
import base64
import json
import logging
from datetime import datetime, timedelta, timezone
from cryptography import x509
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives import hashes
from cryptography.x509.oid import ExtensionOID
from utils.cert_issuer import ca_signed, cas_by_ski
from services.cert.issued_lookup import (
    apply_persisted_revocation, apply_persisted_revocations)

logger = logging.getLogger(__name__)


def _certificate_fingerprint(crt):
    """SHA-256 of the stored certificate, None when the record holds none yet."""
    if not crt:
        return None
    try:
        cert = x509.load_pem_x509_certificate(base64.b64decode(crt), default_backend())
        return cert.fingerprint(hashes.SHA256()).hex()
    except Exception:
        return f'raw:{crt}'


def _marked_entry(row, record):
    """The audit entry of a row the repair marked revoked from its CA's record."""
    name = row.descr or row.subject or f'Cert #{row.id}'
    return dict(action='cert_revoked', resource_type='certificate', resource_id=str(row.id),
                resource_name=name,
                details=(f'Revoked certificate: {name} - serial {row.serial_number}, CA {row.caref} - '
                         f'Reason: {record.revoke_reason or "unspecified"} (origin: recorded revocation)'))


def _keeper(cas_with_ski):
    """The record the others merge into: parent link and key, then parent link, then key."""
    keeper = None
    for c in cas_with_ski:
        if c.caref and c.has_private_key:
            keeper = c
            break
    if not keeper:
        for c in cas_with_ski:
            if c.caref:
                keeper = c
                break
    if not keeper:
        for c in cas_with_ski:
            if c.has_private_key:
                keeper = c
                break
    if not keeper:
        keeper = cas_with_ski[0]
    return keeper


def _lock_moved_certificates(db, groups):
    """Certificate rows before CA rows, as an issuance or a renewal locks them: every certificate
    the merges move is locked before the first CA row of the phase is written."""
    from models import Certificate
    moved = [c.refid for group in groups for c in group if c.id != _keeper(group).id]
    if moved:
        with db.session.no_autoflush:
            db.session.query(Certificate.id).filter(Certificate.caref.in_(moved)).order_by(
                Certificate.id).with_for_update().all()


def _merge_ca_group(db, cas_with_ski, stats):
    """Merge records of one CA into the best of them (parent link, then key)."""
    keeper = _keeper(cas_with_ski)
    latest = max(cas_with_ski, key=lambda c: c.id)
    if latest.descr != keeper.descr:
        logger.info(f"SKI/AKI backfill: renaming keeper '{keeper.descr}' -> '{latest.descr}'")
        keeper.descr = latest.descr
    if not keeper.caref:
        for c in cas_with_ski:
            if c.caref:
                keeper.caref = c.caref
                break
    if not keeper.has_private_key:
        for c in cas_with_ski:
            if c.prv:
                keeper.prv = c.prv
                break
            if c.hsm_key_id:
                # One HSM key, one CA (uq_ca_hsm_key_id): the duplicate lets go first
                key_id, c.hsm_key_id = c.hsm_key_id, None
                db.session.flush()
                keeper.hsm_key_id = key_id
                break

    for c in cas_with_ski:
        if c.id == keeper.id:
            continue
        try:
            with db.session.begin_nested():
                _move_ca_dependents(db, c, keeper)
                _move_ca_settings(c, keeper)
                # Raw SQL to avoid ORM cascade issues with incomplete schemas
                db.session.execute(db.text("DELETE FROM certificate_authorities WHERE id = :id"), {'id': c.id})
        except Exception as exc:
            logger.warning(f"SKI/AKI backfill: CA '{c.descr}' (id={c.id}) not merged into id={keeper.id}: {exc}")
            continue
        db.session.expunge(c)
        logger.info(f"SKI/AKI backfill: dedup CA '{c.descr}' (id={c.id}) -> merged into '{keeper.descr}' (id={keeper.id})")
        stats['deduplicated'] += 1


# Derived per-CA data the keeper regenerates; every other reference moves to it
# (CRL history included: CRL numbers must not restart below the published ones)
_DISCARDED_WITH_CA = {'ocsp_responses'}
# Tables unique on (CA, column): the duplicate's rows the keeper already has are dropped
# (a CRL number the keeper holds stays used: the highest number survives either way)
_UNIQUE_PER_CA = {'ca_template_pins': 'template_id', 'crl_deploy_bindings': 'target_id',
                  'crl_metadata': 'crl_number'}
# Parent references declared without a foreign key
_UNDECLARED_CAREF = (('certificate_authorities', 'caref'), ('crls', 'caref'),
                     ('ca_cross_certificates', 'issuer_caref'))


def _move_ca_settings(dupe, keeper):
    """Settings, the SCEP challenge and publication flags of *dupe* follow *keeper*, as on a cross conversion."""
    from models import SystemConfig
    from services.ca.cross_repair import _move_publication, _move_scep_challenge, _move_settings
    scep_cfg = SystemConfig.query.filter_by(key='scep_ca_id').first()
    from services.deletion_blockers import setting_names_ca
    was_scep_ca = bool(scep_cfg and setting_names_ca(scep_cfg.value, dupe))
    _move_settings(dupe, keeper)
    _move_scep_challenge(dupe, keeper, was_scep_ca)
    _move_publication(dupe, keeper)


def _move_ca_dependents(db, dupe, keeper):
    """Point every row referencing *dupe* (by refid or id) at *keeper*, so none is orphaned."""
    crosses = db.metadata.tables['ca_cross_certificates']
    from services.ca.cross_certs import served_for
    # At most one served row per CA after the move: a usable one wins, the keeper's otherwise
    keeper_serves = db.session.query(crosses.c.id).filter(
        crosses.c.ca_id == keeper.id, crosses.c.served.is_(True)).first() is not None
    if served_for(keeper) is None and served_for(dupe) is not None:
        db.session.execute(crosses.update().where(crosses.c.ca_id == keeper.id).values(served=False))
    elif keeper_serves:
        db.session.execute(crosses.update().where(crosses.c.ca_id == dupe.id).values(served=False))
    for table in db.metadata.sorted_tables:
        for fk in table.foreign_keys:
            if fk.column.table.name != 'certificate_authorities' or fk.column.name not in ('id', 'refid'):
                continue
            column = fk.parent.name
            old, new = ((dupe.refid, keeper.refid) if fk.column.name == 'refid' else (dupe.id, keeper.id))
            if table.name in _DISCARDED_WITH_CA:
                db.session.execute(table.delete().where(fk.parent == old))
            elif table.name in _UNIQUE_PER_CA:
                other = table.c[_UNIQUE_PER_CA[table.name]]
                db.session.execute(table.delete().where(
                    (fk.parent == old) & other.in_(db.select(other).where(fk.parent == new))))
                db.session.execute(table.update().where(fk.parent == old).values({column: new}))
            else:
                db.session.execute(table.update().where(fk.parent == old).values({column: new}))
    for name, column in _UNDECLARED_CAREF:
        table = db.metadata.tables[name]
        db.session.execute(table.update().where(table.c[column] == dupe.refid).values({column: keeper.refid}))


def _commit(db, what):
    try:
        db.session.commit()
    except Exception as _commit_err:
        db.session.rollback()
        logger.error(f"SKI/AKI backfill: commit of the {what} failed: {_commit_err}", exc_info=True)
        raise


def _drop_disproven_parents(db, CA, stats):
    """Phase 1b: a parent linked without a confirmation that ``may_drop_parent`` allows to remove
    is replaced by the one that is the issuer, or none; audited."""
    from services.ca import parent_confirmation
    by_refid = {c.refid: c for c in CA.query.all()}
    dropped = []
    for ca in by_refid.values():
        parent = by_refid.get(ca.caref) if ca.caref else None
        if parent is None or ca.parent_confirmed_at is not None or not ca.crt:
            continue
        try:
            cert = x509.load_pem_x509_certificate(base64.b64decode(ca.crt))
        except Exception:
            continue
        before = (ca.caref, ca.parent_confirmed_by, ca.parent_confirmed_at)
        try:
            if not parent_confirmation.may_drop_parent(ca, cert, parent):
                continue
            parent_confirmation.settle_parent(ca, cert)
        except Exception:
            # One CA that cannot be settled keeps its link and stops neither this phase nor the next
            ca.caref, ca.parent_confirmed_by, ca.parent_confirmed_at = before
            ca.__dict__.pop('_dropped_parent', None)
            logger.warning(f"SKI/AKI chain repair: parent of CA '{ca.descr}' left as is", exc_info=True)
            continue
        dropped.append(ca)
    stats['unlinked_cas'] = sum(1 for ca in dropped if parent_confirmation.drops_parent(ca))
    if not dropped:
        return
    try:
        db.session.commit()
    except Exception:
        db.session.rollback()
        logger.error('SKI/AKI chain repair: disproven parent links not dropped', exc_info=True)
        raise
    logger.info(f"SKI/AKI chain repair: dropped {stats['unlinked_cas']} parent links their issuer disproves")
    for ca in dropped:
        parent_confirmation.audit_dropped(ca, username='system')


def backfill_ski_aki():
    """Extract and store SKI/AKI for all certs/CAs missing them, then repair chains."""
    from models import db, CA, Certificate

    stats = {
        'updated_cas': 0,
        'updated_certs': 0,
        'rechained_cas': 0,
        'rechained_certs': 0,
        'deduplicated': 0,
        'same_key_distinct_certs': 0,
        'orphan_cas': 0,
        'orphan_certs': 0,
        'total_cas': 0,
        'total_certs': 0,
    }

    stats['total_cas'] = CA.query.count()
    stats['total_certs'] = Certificate.query.count()

    # --- CAs: populate SKI ---
    cas = CA.query.filter(
        CA.crt.isnot(None), CA.crt != '',
        CA.ski.is_(None)
    ).all()

    for ca in cas:
        try:
            pem = base64.b64decode(ca.crt)
            if isinstance(pem, bytes):
                pem_str = pem.decode('utf-8')
            else:
                pem_str = pem
            cert_obj = x509.load_pem_x509_certificate(pem_str.encode(), default_backend())
            ext = cert_obj.extensions.get_extension_for_oid(ExtensionOID.SUBJECT_KEY_IDENTIFIER)
            ca.ski = ext.value.key_identifier.hex(':').upper()
            stats['updated_cas'] += 1
        except Exception:
            pass  # Cert may not have SKI extension
    # CA rows written in a transaction of their own: a later phase locks certificates, which an
    # issuance or a renewal locks before CA rows
    if stats['updated_cas']:
        _commit(db, 'CA identifiers')

    # --- Certificates: populate AKI + SKI ---
    certs = Certificate.query.filter(
        Certificate.crt.isnot(None), Certificate.crt != '',
        Certificate.aki.is_(None)
    ).all()

    for cert in certs:
        try:
            pem = base64.b64decode(cert.crt)
            if isinstance(pem, bytes):
                pem_str = pem.decode('utf-8')
            else:
                pem_str = pem
            cert_obj = x509.load_pem_x509_certificate(pem_str.encode(), default_backend())

            try:
                ext = cert_obj.extensions.get_extension_for_oid(ExtensionOID.AUTHORITY_KEY_IDENTIFIER)
                if ext.value.key_identifier:
                    cert.aki = ext.value.key_identifier.hex(':').upper()
            except Exception:
                pass

            try:
                ext = cert_obj.extensions.get_extension_for_oid(ExtensionOID.SUBJECT_KEY_IDENTIFIER)
                cert.ski = ext.value.key_identifier.hex(':').upper()
            except Exception:
                pass

            stats['updated_certs'] += 1
        except Exception:
            pass

    if stats['updated_cas'] or stats['updated_certs']:
        _commit(db, 'certificate identifiers')
        logger.info(f"SKI/AKI backfill: updated {stats['updated_cas']} CAs, {stats['updated_certs']} certificates")
    else:
        logger.debug("SKI/AKI backfill: all records up to date")

    _drop_disproven_parents(db, CA, stats)

    # --- Phase 2: Re-chain orphan CAs (caref empty but AKI available) ---
    orphan_cas_list = CA.query.filter(
        CA.caref.is_(None) | (CA.caref == ''),
        CA.crt.isnot(None), CA.crt != ''
    ).all()

    rechained = []
    for ca in orphan_cas_list:
        try:
            pem = base64.b64decode(ca.crt)
            cert_obj = x509.load_pem_x509_certificate(
                pem.decode('utf-8').encode() if isinstance(pem, bytes) else pem.encode(),
                default_backend()
            )
            try:
                ext = cert_obj.extensions.get_extension_for_oid(ExtensionOID.AUTHORITY_KEY_IDENTIFIER)
                if ext.value.key_identifier:
                    aki = ext.value.key_identifier.hex(':').upper()
                else:
                    continue
            except Exception:
                continue  # Self-signed root, no AKI

            if aki == ca.ski:
                continue

            # The AKI only names a key: the parent is the CA whose key verifies the signature
            from services.import_service import relink_parent_caref
            parent_refid = relink_parent_caref(cert_obj, None, exclude_ca_id=ca.id)
            parent = CA.query.filter_by(refid=parent_refid).first() if parent_refid else None
            if parent:
                from auth.certificate_sessions import blocked_before
                rechained.append((ca, ca.descr, blocked_before(ca)))
                ca.caref = parent.refid
                stats['rechained_cas'] += 1
                logger.info(f"SKI/AKI backfill: re-chained CA '{ca.descr}' -> parent '{parent.descr}'")
        except Exception:
            pass
    if stats['rechained_cas']:
        _commit(db, 'CA re-chaining')
        # Linked under a revoked or held parent: the sessions of the certificates below it end
        from auth.certificate_sessions import close_if_now_blocked
        for ca, name, was_blocked in rechained:
            close_if_now_blocked(ca, was_blocked, f'their CA {name} was linked by chain repair '
                                 'under a revoked or held parent')

    # --- Phase 3: Re-chain orphan certificates ---
    # Include certs with NULL/empty caref AND certs whose caref points to a non-existent CA
    ca_refids = set(ca.refid for ca in CA.query.with_entities(CA.refid).all())
    
    orphan_certs_list = Certificate.query.filter(
        Certificate.aki.isnot(None)
    ).all()

    for cert in orphan_certs_list:
        # Skip if caref is valid (points to existing CA)
        if cert.caref and cert.caref in ca_refids:
            continue
        try:
            # The AKI only names a key: the CA must also verify the signature
            leaf = x509.load_pem_x509_certificate(base64.b64decode(cert.crt)) if cert.crt else None
            parent = next((ca for ca in cas_by_ski(cert.aki) if leaf is not None and ca_signed(ca, leaf)), None)
            if parent:
                old_caref = cert.caref
                cert.caref = parent.refid
                apply_persisted_revocation(cert)  # the CA's record of the serial comes with the link
                stats['rechained_certs'] += 1
                logger.info(f"SKI/AKI backfill: re-chained cert '{cert.descr}' (caref={old_caref}) -> CA '{parent.descr}'")
        except Exception:
            pass

    # Rows left unrevoked beside their CA's record of the serial; a failure stops neither
    # phase 4 nor 5
    marked = []
    stats['revoked_from_records'] = 0
    try:
        with db.session.begin_nested():
            marked = [_marked_entry(row, record) for row, record in apply_persisted_revocations()]
            stats['revoked_from_records'] = len(marked)
    except Exception as e:
        marked = []
        stats['revoked_from_records'] = 0
        logger.error(f"SKI/AKI chain repair: recorded revocations not applied: {e}", exc_info=True)

    # --- Phase 4: Deduplicate CAs with same SKI ---
    # Only records holding the same certificate are one CA: a cross-certificate
    # shares the SKI of the root it cross-signs, and a record without one has
    # nothing the keeper could take over.
    from sqlalchemy import func
    dupes = db.session.query(CA.ski).filter(CA.ski.isnot(None)).group_by(CA.ski).having(func.count(CA.id) > 1).all()
    merges = []
    for (dupe_ski,) in dupes:
        cas_with_ski = CA.query.filter(CA.ski == dupe_ski).order_by(CA.id.asc()).all()
        by_cert = {}
        for c in cas_with_ski:
            fingerprint = _certificate_fingerprint(c.crt)
            if fingerprint:
                by_cert.setdefault(fingerprint, []).append(c)
        if len(by_cert) > 1:
            stats['same_key_distinct_certs'] += 1
            logger.info(f"SKI/AKI backfill: CAs {[c.id for c in cas_with_ski]} share SKI {dupe_ski} "
                           f"with distinct certificates (cross-certificate?), not merged")
        merges.extend(group for group in by_cert.values() if len(group) > 1)
    _lock_moved_certificates(db, merges)
    for group in merges:
        _merge_ca_group(db, group, stats)

    if (stats['rechained_cas'] or stats['rechained_certs'] or stats['deduplicated']
            or stats['revoked_from_records']):
        try:
            db.session.commit()
        except Exception as _commit_err:
            db.session.rollback()
            logger.error(f"Commit failed in services/ski_aki_backfill.py:212: {_commit_err}", exc_info=True)
            raise
        logger.info(f"SKI/AKI chain repair: re-chained {stats['rechained_cas']} CAs, {stats['rechained_certs']} certs, "
                    f"deduplicated {stats['deduplicated']} CAs, marked {stats['revoked_from_records']} certs "
                    f"revoked from their records")
        # Recorded once the marks are durable (log_action commits)
        from services.audit_service import AuditService
        for entry in marked:
            AuditService.log_action(username='system', **entry)

    # Phase 5: Populate subject_cn for certificates missing it
    certs_missing_cn = Certificate.query.filter(
        (Certificate.subject_cn.is_(None)) | (Certificate.subject_cn == '')
    ).all()
    for cert in certs_missing_cn:
        cn = None
        # Try extracting from subject string
        if cert.subject:
            import re
            m = re.search(r'CN=([^,]+)', cert.subject)
            if m:
                cn = m.group(1).strip()
        # Try extracting from PEM
        if not cn and cert.crt:
            try:
                pem_bytes = base64.b64decode(cert.crt)
                x509_cert = x509.load_pem_x509_certificate(pem_bytes, default_backend())
                for attr in x509_cert.subject:
                    if attr.oid == x509.oid.NameOID.COMMON_NAME:
                        cn = attr.value
                        break
            except Exception:
                pass
        if not cn:
            cn = cert.descr
        if cn:
            cert.subject_cn = cn
            stats.setdefault('populated_cn', 0)
            stats['populated_cn'] += 1
    if certs_missing_cn:
        try:
            db.session.commit()
        except Exception as _commit_err:
            db.session.rollback()
            logger.error(f"Commit failed in services/ski_aki_backfill.py:245: {_commit_err}", exc_info=True)
            raise
        if stats.get('populated_cn'):
            logger.info(f"SKI/AKI backfill: populated subject_cn for {stats['populated_cn']} certificates")

    # Count remaining orphans after repair (certs with invalid/missing caref)
    ca_refids_final = set(ca.refid for ca in CA.query.with_entities(CA.refid).all())
    stats['orphan_cas'] = CA.query.filter(
        CA.caref.is_(None) | (CA.caref == ''),
        CA.ski.isnot(None),
        CA.crt.isnot(None), CA.crt != '',
        CA.subject != CA.issuer
    ).count()
    orphan_cert_count = 0
    for cert in Certificate.query.filter(Certificate.aki.isnot(None)).all():
        if not cert.caref or cert.caref not in ca_refids_final:
            orphan_cert_count += 1
    stats['orphan_certs'] = orphan_cert_count

    _store_last_run(stats)
    return stats


# The last run's counts, read by every web worker and HA node: the run happens in the
# scheduler process (or on the leader), never in the process that answers the route
STATS_KEY = 'chain_repair.last_run'
# A run now handed to the scheduler process: the task status it was asked from, until a run ends
REQUEST_KEY = 'chain_repair.requested'
# A request no scheduler took within this long is not shown as running any more
REQUEST_TTL = timedelta(hours=1)


def _store_last_run(stats):
    from sqlalchemy.exc import IntegrityError
    from models import SystemConfig, db
    from utils.datetime_utils import utc_isoformat, utc_now
    value = json.dumps({'finished_at': utc_isoformat(utc_now()), 'stats': stats})
    for attempt in (1, 2):
        try:
            row = SystemConfig.query.filter_by(key=STATS_KEY).first()
            if row is None:
                db.session.add(SystemConfig(key=STATS_KEY, value=value,
                                            description='Counts of the last chain repair'))
            else:
                row.value = value
            # The run asked is over, in the same commit as its counts
            SystemConfig.query.filter_by(key=REQUEST_KEY).delete(synchronize_session=False)
            db.session.commit()
            return
        except IntegrityError:
            db.session.rollback()  # another run created the row first: update it
            if attempt == 2:
                raise
        except Exception:
            db.session.rollback()
            logger.error('SKI/AKI chain repair: counts of this run not stored', exc_info=True)
            raise


def get_last_run():
    """{'finished_at', 'stats'} of the last run, or None before the first one."""
    from models import SystemConfig
    row = SystemConfig.query.filter_by(key=STATS_KEY).first()
    try:
        record = json.loads(row.value) if row is not None and row.value else None
    except ValueError:
        return None
    if not isinstance(record, dict) or not isinstance(record.get('stats'), dict):
        return None
    return record


def _marker(status):
    return [(status or {}).get('run_count'), (status or {}).get('last_run')]


def note_requested(status):
    """Record a run now the scheduler process has not run yet, asked from task *status*."""
    from sqlalchemy.exc import IntegrityError
    from models import SystemConfig, db
    from utils.datetime_utils import utc_isoformat, utc_now
    value = json.dumps({'requested_at': utc_isoformat(utc_now()), 'task': _marker(status)})
    for attempt in (1, 2):
        try:
            row = SystemConfig.query.filter_by(key=REQUEST_KEY).first()
            if row is None:
                db.session.add(SystemConfig(key=REQUEST_KEY, value=value,
                                            description='Chain repair asked of the scheduler'))
            else:
                row.value = value
            db.session.commit()
            return
        except IntegrityError:
            db.session.rollback()  # another admin asked at the same time: update that row
            if attempt == 2:
                raise


def requested_running(status):
    """Whether a run asked of the scheduler is still going: asked from *status*, which has not
    moved since, no run has ended, and the request is younger than REQUEST_TTL."""
    from models import SystemConfig
    from utils.datetime_utils import utc_now
    row = SystemConfig.query.filter_by(key=REQUEST_KEY).first()
    try:
        record = json.loads(row.value) if row is not None and row.value else None
        asked = datetime.fromisoformat(record['requested_at'].replace('Z', '+00:00'))
    except (ValueError, TypeError, KeyError, AttributeError):
        return False
    if asked.tzinfo is None:
        asked = asked.replace(tzinfo=timezone.utc)
    now = utc_now()
    now = now if now.tzinfo else now.replace(tzinfo=timezone.utc)
    return record.get('task') == _marker(status) and now - asked < REQUEST_TTL
