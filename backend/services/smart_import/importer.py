"""
Smart Importer - Execute the actual import of parsed objects

Handles:
- Certificate import (with chain building)
- CA import (respecting hierarchy)
- Key association
- CSR import
- Audit logging
"""

import base64
import json
import logging
import secrets
from typing import List, Dict, Optional, Any
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from cryptography import x509
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives.serialization import load_der_public_key

from flask import has_request_context, request
from sqlalchemy.exc import IntegrityError
from fips_mode import FipsRestricted
from utils.key_codec import refuse_eddsa_key
from utils.key_cost import PREVIEWED, RequestTooCostly
from utils.cert_issuer import is_self_signed
from utils.certificate_readability import UnreadableCertificate
from utils.trusted_proxy import client_ip
from services.ca import labels as ca_label_rules, tags as ca_tags
from models import db, Certificate, CA, AuditLog
from models.ca_parent_lock import ParentGone
from .parser import ImportParts, ParsedObject, ObjectType, SmartParser
from .chain_builder import ChainBuilder, ChainInfo
from security.encryption import encrypt_private_key


def _encrypt_prv(raw_pem: str) -> str:
    """The stored form of a private key: base64 of the PEM, encrypted at rest
    like every other import path."""
    return encrypt_private_key(base64.b64encode(raw_pem.encode()).decode())
from .matcher import KeyMatcher
from utils.foreign_algorithms import comparable_spki
from utils.cert_issuer import signing_ca_candidates, signing_ca_for
from .validator import ImportValidator, ValidationResult
from utils import key_algorithms
from utils.cooperative import give_turn
from utils.datetime_utils import utc_now
from utils.key_type import unsignable_csr_key, weak_ca_key_refusal

logger = logging.getLogger(__name__)

# Rows one read, then one insert, takes while the import holds the write lock
WRITTEN_TOGETHER = 100


def _weak_ca_key(key_obj: Optional[ParsedObject]) -> Optional[str]:
    """``weak_ca_key_refusal`` of a matched key, on its public half: the private one is not read again."""
    return weak_ca_key_refusal(load_der_public_key(key_obj.spki)) if key_obj else None


def _stored_cert(ca):
    try:
        return x509.load_pem_x509_certificate(base64.b64decode(ca.crt), default_backend())
    except Exception:
        return None


def _spki_der(cert):
    """SubjectPublicKeyInfo compared as cross_certs.self_signed_counterpart compares it."""
    return comparable_spki(cert)


def _selected(objects: List[ParsedObject], options: Dict) -> Optional[List[ParsedObject]]:
    """The objects ``selected_indices`` keeps (all without it), None for an invalid list.
    Same parse as the analysis: its positions name the objects the preview kept."""
    selected = options.get("selected_indices")
    if selected is None:
        return objects
    if not isinstance(selected, list) or not all(
            type(i) is int and 0 <= i < len(objects) for i in selected):
        return None
    keep = set(selected)
    return [o for i, o in enumerate(objects) if i in keep]


def _ca_labels(objects: List[ParsedObject], options: Dict):
    """``ca_labels`` as {object: (name or None, description or None)}, or the reason it is refused.
    Its keys are positions in the analysis object list, as for ``selected_indices`` (issue #459)."""
    raw = options.get("ca_labels")
    if raw is None:
        return {}, None
    if not isinstance(raw, dict):
        return None, "ca_labels must map analysis positions to {name, description}"
    labels = {}
    for key, value in raw.items():
        # str.isdigit() also accepts digits such as '\u00b2' that int() refuses
        position = int(key) if isinstance(key, str) and key.isascii() and key.isdigit() else None
        if position is None or position >= len(objects) or not isinstance(value, dict):
            return None, "ca_labels must map analysis positions to {name, description}"
        name = value.get("name")
        if name is not None and not isinstance(name, str):
            return None, f"ca_labels[{key}]: name must be a string or null"
        name = name or ""
        description = value.get("description")
        error = (name.strip() and ca_label_rules.name_error(name)) or ca_label_rules.description_error(description)
        if error:
            return None, f"ca_labels[{key}]: {error}"
        labels[id(objects[position])] = (name.strip() or None, ca_label_rules.stored_description(description))
    return labels, None


class _ItemRefused(Exception):
    """An object of the bundle that refuses the whole import, with the message naming it."""


class ChainRefused(ValueError):
    """A CA of ``stage_cas`` that refuses the import it came with; the message is for the caller."""


def _is_ca_import_target(obj: ParsedObject) -> bool:
    """True when a certificate belongs in the CA import path (permission-sensitive).

    BasicConstraints CA:true is the primary signal. Legacy roots sometimes omit
    BC but still assert keyCertSign — treat those as CA material for gating and
    routing so they cannot slip into the leaf-certificate import path.
    """
    return obj.is_ca or obj.key_cert_sign


# Verifications one import runs with the CAs that share the name of an issuer, the first of each name not counted;
# a CA is verified several times with each: 19 of one name
MAX_NAMESAKES = 3000
CA_WEIGHT = 8


@dataclass
class ImportResult:
    """Result of an import operation"""
    success: bool = True
    certificates_imported: int = 0
    cas_imported: int = 0
    # CAs waiting here (pending, or holding a renewal request) that received their certificate
    cas_completed: int = 0
    keys_matched: int = 0
    csrs_imported: int = 0
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    warning_details: List[Dict] = field(default_factory=list)
    imported_ids: Dict[str, List[int]] = field(default_factory=lambda: {
        "certificates": [],
        "cas": [],
        "completed_cas": [],
        "csrs": []
    })
    # CAs left without a parent whose signature cannot be checked here, with the one proposed
    unverifiable_parents: List[Dict] = field(default_factory=list)
    
    def to_dict(self) -> Dict:
        return {
            "success": self.success,
            "certificates_imported": self.certificates_imported,
            "cas_imported": self.cas_imported,
            "cas_completed": self.cas_completed,
            "keys_matched": self.keys_matched,
            "csrs_imported": self.csrs_imported,
            "errors": self.errors,
            "warnings": self.warnings,
            "warning_details": self.warning_details,
            "imported_ids": self.imported_ids,
            "unverifiable_parents": self.unverifiable_parents,
        }

    def cancel(self, error: str):
        """The import rolled back: nothing it counted, stored or warned about is reported."""
        fresh = ImportResult(success=False, errors=[*self.errors, error])
        self.__dict__.update(fresh.__dict__)


@dataclass
class AnalysisResult:
    """Result of content analysis (before import)"""
    objects: List[Dict] = field(default_factory=list)
    chains: List[Dict] = field(default_factory=list)
    matching: Dict = field(default_factory=dict)
    validation: Dict = field(default_factory=dict)
    summary: Dict = field(default_factory=dict)
    
    def to_dict(self) -> Dict:
        return {
            "objects": self.objects,
            "chains": self.chains,
            "matching": self.matching,
            "validation": self.validation,
            "summary": self.summary
        }


class SmartImporter:
    """
    Main class for smart import operations.
    
    Usage:
        importer = SmartImporter()
        
        # Step 1: Analyze content
        analysis = importer.analyze(content, password)
        
        # Step 2: Execute import (after user confirmation)
        result = importer.execute(content, password, options)
    """
    
    def __init__(self):
        self.parser = SmartParser()
        self.chain_builder = ChainBuilder()
        self.matcher = KeyMatcher()
        self.validator = ImportValidator()
        self._pending_audit = []
        self._attached_cross = []
        self._deferred = []
        # CAs completed here: (CA, its parent warnings as (position in result.warnings, text), its Deferred)
        self._completed = []
        self._parsed = None
        # What `_prepare` made before the first write, by id() of the parsed object
        self._sealed, self._rows = {}, {}

    def _parse(self, content, password) -> List[ParsedObject]:
        """The parse of *content*, run once for ``imports_cas`` then ``execute``: each costs key derivations."""
        if self._parsed is not None and self._parsed[0] is content and self._parsed[1] == password:
            objects = self._parsed[2]
        else:
            objects = self._parse_fresh(content, password)
        self._parsed = None
        return objects
    
    def _parse_fresh(self, content, password) -> List[ParsedObject]:
        """Objects of *content*: one text, or the (file name, text) parts the import form sends."""
        parts = content if isinstance(content, ImportParts) else [(None, content)]
        # Before any parsing, as the other imports: the FIPS provider cannot load an EdDSA key
        for _name, text in parts:
            refuse_eddsa_key(text, 'the imported file')
        objects = self.parser.parse_parts(parts, password)
        key_algorithms.refuse_unapproved_mldsa((o.key_algorithm for o in objects), 'the imported file')
        return objects

    def analyze(self, content: str | bytes, password=None, include_pem: bool = False) -> AnalysisResult:
        """
        Analyze content without importing.
        
        Args:
            content: PEM/DER/PKCS12 content, or ImportParts of (file name or None, content)
            password: Optional password for encrypted content, or a list tried in turn
            include_pem: add `pem` to each certificate and private key (what the caller gave, opened)
            
        Returns:
            AnalysisResult with detected objects and validation info
        """
        result = AnalysisResult()
        
        # Parse content; nothing is stored
        self.parser.use = PREVIEWED
        objects = self._parse_fresh(content, password)

        # Build chains
        chains = self.chain_builder.build_chains(objects)

        # Match keys
        matching = self.matcher.match_all(objects)
        result.matching = matching

        # Serialized last: the chains set chain_position and chain_depth on the objects, the match their key indices
        result.chains = [c.to_dict() for c in chains]
        result.objects = [o.to_dict() for o in objects]
        if include_pem:
            for obj, entry in zip(objects, result.objects):
                # A key still sealed (no password, or a wrong one) has no usable PEM to hand back
                if obj.type == ObjectType.CERTIFICATE or (
                        obj.type == ObjectType.PRIVATE_KEY and not obj.error
                        and 'ENCRYPTED' not in obj.raw_pem):
                    entry['pem'] = obj.raw_pem
        
        # Validate; what the parse could not read comes first
        validation = self.validator.validate_all(objects, chains)
        errors = [message for kind, message in self.parser.problems if kind == 'error']
        validation.errors[:0] = errors
        validation.warnings[:0] = [message for kind, message in self.parser.problems if kind == 'warning']
        validation.is_valid = validation.is_valid and not errors
        result.validation = validation.to_dict()
        
        # Summary
        certs = [o for o in objects if o.type == ObjectType.CERTIFICATE]
        cas = [o for o in certs if _is_ca_import_target(o)]
        keys = [o for o in objects if o.type == ObjectType.PRIVATE_KEY]
        csrs = [o for o in objects if o.type == ObjectType.CSR]
        
        result.summary = {
            "total_objects": len(objects),
            "certificates": len(certs) - len(cas),  # Leaf certs only
            "cas": len(cas),
            "private_keys": len(keys),
            "csrs": len(csrs),
            "matched_key_pairs": len(matching.get("matched_pairs", [])),
            "orphan_keys": len(matching.get("orphan_keys", [])),
            "chains_complete": sum(1 for c in chains if c.is_complete),
            "chains_incomplete": sum(1 for c in chains if not c.is_complete),
            "is_valid": validation.is_valid,
            "error_count": len(validation.errors),
            "warning_count": len(validation.warnings)
        }
        
        return result
    
    def imports_cas(self, content: str | bytes, password=None, options: Optional[Dict] = None) -> bool:
        """Whether ``execute`` with these options would import a CA certificate."""
        options = options or {}
        if not options.get("import_cas", True):
            return False
        objects = self._parse_fresh(content, password)
        self._parsed = (content, password, objects)
        objects = _selected(objects, options) or []
        return any(o.type == ObjectType.CERTIFICATE and _is_ca_import_target(o) for o in objects)

    def execute(
        self,
        content: str | bytes,
        password=None,
        options: Optional[Dict] = None,
        username: str = "system"
    ) -> ImportResult:
        """
        Execute the import.
        
        Args:
            content: PEM/DER/PKCS12 content
            password: Optional password, or a list tried in turn
            options: Import options:
                - import_cas: bool (default True)
                - import_certs: bool (default True)
                - import_csrs: bool (default True)
                - import_keys: bool (default True)
                - selected_indices: positions in the analysis object list (default all)
                - skip_duplicates: bool (default True)
                - description_prefix: str (default "Imported: ")
                - ca_tag: the tag of the CAs created (#499); a CA already here keeps its own
            username: User performing import
            
        Returns:
            ImportResult with import details
        """
        options = options or {}
        import_cas = options.get("import_cas", True)
        import_certs = options.get("import_certs", True)
        import_csrs = options.get("import_csrs", True)
        skip_duplicates = options.get("skip_duplicates", True)
        desc_prefix = options.get("description_prefix", "Imported: ")
        
        result = ImportResult()
        self._pending_audit = []
        self._attached_cross = []
        self._deferred = []
        # CAs completed here: (CA, its parent warnings as (position in result.warnings, text), its Deferred)
        self._completed = []
        committed, submitted = False, []

        try:
            # Parse; a block or a file that gave no object is reported, never skipped in silence
            objects = self._parse(content, password)
            result.warnings.extend(message for _kind, message in self.parser.problems)
            labels, labels_error = _ca_labels(objects, options)
            tag, tag_error = ca_tags.to_store(options.get("ca_tag"))
            labels_error = labels_error or (tag_error and f"ca_tag: {tag_error}")
            if labels_error:
                result.success = False
                result.errors.append(labels_error)
                return result
            objects = _selected(objects, options)
            if objects is None:
                result.success = False
                result.errors.append("selected_indices must list positions of the analysed objects")
                return result
            if not options.get("import_keys", True):
                objects = [o for o in objects if o.type != ObjectType.PRIVATE_KEY]
            unusable = [o.error for o in objects if o.type == ObjectType.PRIVATE_KEY and o.error]
            if unusable:  # importing the certificates without their key would hide it
                result.success = False
                result.errors.extend(f"Private key cannot be used: {e}" for e in unusable)
                return result
            if import_csrs:  # refused as the upload refuses it, before anything is imported
                refused = [f"CSR '{self._get_cn(o)}' refused: {reason}" for o in objects
                           if o.type == ObjectType.CSR
                           and (reason := unsignable_csr_key(x509.load_pem_x509_csr(o.raw_pem.encode())))]
                if refused:
                    result.success = False
                    result.errors.extend(refused)
                    return result

            self._refuse_namesakes(objects)

            # Build chains
            chains = self.chain_builder.build_chains(objects)
            
            # Match keys
            matching = self.matcher.match_all(objects)
            
            # From the first write to the commit SQLite lets no other writer in: what costs is done before
            self._prepare(objects, matching, username, import_cas, import_certs, import_csrs)

            # Import CAs first (respecting hierarchy)
            if import_cas:
                self._import_cas(objects, chains, matching, result, desc_prefix, username, skip_duplicates,
                                 labels, tag)
            
            # Import certificates
            if import_certs:
                self._import_certificates(objects, chains, matching, result, desc_prefix, username, skip_duplicates)
            
            # Import CSRs
            if import_csrs:
                self._import_csrs(objects, matching, result, desc_prefix, username)

            self._note_deferred_audits(username)
            self._stage_audit()
            # Snapshotted before the commit expires the rows, announced once it holds
            submitted = [self._rows[id(o)].to_dict() for o in objects if o.type == ObjectType.CSR] \
                if import_csrs else []
            db.session.commit()
            committed = True
        except (FipsRestricted, UnreadableCertificate, RequestTooCostly, ParentGone):
            db.session.rollback()
            raise
        except _ItemRefused as e:
            # Nothing of the bundle is kept: the CA waiting for the certificate stays as it was
            db.session.rollback()
            result.cancel(str(e))
        except IntegrityError:
            # A row stored concurrently under the same (CA, serial): no SQL reaches the user
            db.session.rollback()
            logger.warning("Smart import refused by a unique constraint", exc_info=True)
            result.cancel(f"Import failed: a certificate is {Certificate.DUPLICATE_SERIAL}")
        except Exception as e:
            db.session.rollback()
            from utils.db_transaction import DEADLOCK_RETRY, is_deadlock
            result.cancel(DEADLOCK_RETRY if is_deadlock(e) else f"Import failed: {str(e)}")

        if committed:
            self._after_commit(result, submitted, username)
        return result

    @staticmethod
    def _refuse_namesakes(objects: List[ParsedObject]):
        """Before any write: storing a certificate verifies it with each CA of its issuer's name, stored or
        imported with it; past the first one of each name, their number is bounded."""
        certs = [o for o in objects if o.type == ObjectType.CERTIFICATE]
        named = Counter(o.subject for o in certs if _is_ca_import_target(o))
        if certs:
            named.update(dict(db.session.query(CA.subject, db.func.count(CA.id)).group_by(CA.subject).all()))
        if sum(max(named[o.issuer] - 1, 0) * (CA_WEIGHT if _is_ca_import_target(o) else 1) for o in certs) > MAX_NAMESAKES:
            raise RequestTooCostly('Too many CAs have the same name as an issuer of this file: import it in several parts')

    def stage_cas(self, content: str, username: str) -> ImportResult:
        """Import the CA certificates of *content* (PEM) as ``execute`` does, audit entries included, in the
        caller's transaction. No commit: the caller calls ``announce_cas`` once its own holds."""
        result = ImportResult()
        self._pending_audit, self._attached_cross, self._deferred, self._completed = [], [], [], []
        objects = self._parse_fresh(content, None)
        result.warnings.extend(message for _kind, message in self.parser.problems)
        chains, matching = self.chain_builder.build_chains(objects), self.matcher.match_all(objects)
        self._prepare(objects, matching, username, True, False, False)
        try:
            self._import_cas(objects, chains, matching, result, '', username, True)
        except _ItemRefused as e:
            raise ChainRefused(str(e)) from e
        self._note_deferred_audits(username)
        self._stage_audit()
        return result

    def announce_cas(self, result: ImportResult, username: str):
        """Sessions, webhooks and announcements of ``stage_cas``, after the caller's commit."""
        self._after_commit(result, [], username)

    def _note_deferred_audits(self, username):
        for deferred in self._deferred:
            self._pending_audit.extend(dict(entry, username=username, success=True)
                                       for entry in deferred.audits)

    def _after_commit(self, result: ImportResult, submitted, username):
        """Sessions, announcements and webhooks once the import holds: each step, one per object
        for the webhooks, is best effort, a failure is logged and never cancels what was committed."""
        from auth.certificate_sessions import close_under_new_cas
        from services.ca import cross_certs, parent_confirmation
        from services.webhook_service import emit_ca_created, emit_cert_imported, emit_csr_submitted

        def ca_created(ca_id):
            ca_obj = db.session.get(CA, ca_id)
            if ca_obj:
                emit_ca_created(ca_obj.to_dict(), actor=username)

        def cert_imported(cid):
            obj = db.session.get(Certificate, cid)
            if obj:
                emit_cert_imported(obj.to_dict(), ca_refid=obj.caref)

        steps = [deferred.run_after_commit for deferred in self._deferred]
        steps.append(lambda: close_under_new_cas(result.imported_ids.get('cas', []), username=username))
        steps.extend((lambda t=target, r=row: cross_certs.announce(t, 'attached', r, username))
                     for target, row in self._attached_cross)
        steps.extend((lambda i=ca_id: ca_created(i)) for ca_id in result.imported_ids.get('cas', []))
        steps.extend((lambda i=cid: cert_imported(i))
                     for cid in result.imported_ids.get('certificates', []))
        steps.extend((lambda c=csr: emit_csr_submitted(c, actor=username)) for csr in submitted)
        with parent_confirmation.one_reading():
            for step in steps:
                give_turn()
                try:
                    step()
                except Exception as e:  # noqa: BLE001 - the import is committed, the rest is best effort
                    logger.error(f"Work after the import commit failed: {e}", exc_info=True)
                    # A database error leaves the transaction aborted (PostgreSQL): the next step starts clean
                    db.session.rollback()
    
    def _import_cas(
        self,
        objects: List[ParsedObject],
        chains: List[ChainInfo],
        matching: Dict,
        result: ImportResult,
        desc_prefix: str,
        username: str,
        skip_duplicates: bool,
        labels: Optional[Dict] = None,
        tag: Optional[str] = None
    ):
        """Import CA certificates; *labels* gives some of them a display name and a description,
        *tag* is the tag of every CA created"""
        
        # Get all CAs from objects
        ca_objects = [o for o in objects if o.type == ObjectType.CERTIFICATE and _is_ca_import_target(o)]
        
        # Self-signed roots first, then the deepest chain position
        ca_objects.sort(key=lambda o: (o.is_self_signed, o.chain_depth), reverse=True)

        # Map old subject to new refid for parent linking
        subject_to_refid: Dict[str, str] = {}
        ski_to_refid: Dict[str, str] = {}
        from services.smart_import.validator import SameSerial, find_existing_cert_by_identity
        same_serial: Dict[str, SameSerial] = {}
        bundle_roots = [o for o in ca_objects if o.is_self_signed and o.ski]
        from services.import_service import (  # imported late: import_service imports this package
            ImportConflict, attach_to_revoke, new_ca_refusal, relink_parent_caref)

        keys = KeyMatcher.keys_by_object(objects, matching)
        for ca_obj in ca_objects:
            give_turn()
            cn = self._get_cn(ca_obj)
            try:
                left = attach_to_revoke(
                    x509.load_pem_x509_certificate(ca_obj.raw_pem.encode(), default_backend()), username)
            except ImportConflict as e:
                if e.held is not None:
                    subject_to_refid.setdefault(ca_obj.subject, e.held.refid)
                    self._note_held(result, ca_obj, e.held)
                    continue
                result.warnings.append(f"Skipped cross-certificate: {cn}: {e}")
                result.warning_details.append({
                    'code': 'cross_certificate_skipped', 'subject': ca_obj.subject, 'issuer': ca_obj.issuer})
                continue
            if left:
                target, (row, notes) = left
                self._attached_cross.append((target, row))
                if row.revoked:
                    notes = ['Its issuer has revoked it already', *notes]
                result.warnings.append('. '.join([f"Attached to CA '{target.descr}': {cn} issued by "
                                                  f"{self._get_cn(ca_obj, issuer=True)}", *notes]))
                result.warning_details.append({
                    'code': 'cross_certificate_attached', 'subject': ca_obj.subject, 'issuer': ca_obj.issuer})
                subject_to_refid.setdefault(ca_obj.subject, target.refid)
                continue

            counterpart = self._cross_counterpart(ca_obj, bundle_roots)
            if counterpart is not None:
                refid = counterpart or subject_to_refid.get(ca_obj.subject)
                attached = self._attach_cross(refid, ca_obj, username)
                if attached is True:
                    result.warnings.append(
                        f"Attached cross-certificate: {cn} issued by {self._get_cn(ca_obj, issuer=True)} "
                        f"(the self-signed {cn} is kept)")
                    result.warning_details.append({
                        'code': 'cross_certificate_attached', 'subject': ca_obj.subject, 'issuer': ca_obj.issuer})
                elif isinstance(attached, CA):
                    self._note_held(result, ca_obj, attached)
                else:
                    result.warnings.append(
                        f"Skipped cross-certificate: {cn} issued by {self._get_cn(ca_obj, issuer=True)} "
                        f"(the self-signed {cn} is kept{'; ' + attached if attached else ''})")
                    result.warning_details.append({
                        'code': 'cross_certificate_skipped', 'subject': ca_obj.subject, 'issuer': ca_obj.issuer})
                if counterpart:
                    subject_to_refid.setdefault(ca_obj.subject, counterpart)
                continue

            # Before the duplicate check: a CA holding a renewal request has this SKI already
            completed = self._complete_pending_ca(ca_obj, keys.get(id(ca_obj)), result, username, labels)
            if completed is not None:
                subject_to_refid[ca_obj.subject] = completed.refid
                if completed.ski:
                    ski_to_refid[completed.ski] = completed.refid
                continue

            # Check duplicate by SKI first, then (serial_number, issuer) + fingerprint (#85)
            if skip_duplicates:
                existing = None
                if ca_obj.ski:
                    same_ski = CA.query.filter_by(ski=ca_obj.ski).order_by(CA.id).all()
                    existing = next((c for c in same_ski if self._is_self_signed_record(c)), None)
                    if existing is None and not ca_obj.is_self_signed and same_ski:
                        existing = same_ski[0]
                if not existing and ca_obj.serial_number:
                    if ca_obj.serial_number not in same_serial:
                        same_serial[ca_obj.serial_number] = SameSerial(
                            CA.query.filter_by(serial_number=ca_obj.serial_number))
                    existing = find_existing_cert_by_identity(
                        CA, ca_obj.serial_number, ca_obj.issuer, ca_obj.raw_pem, same_serial[ca_obj.serial_number])
                if existing:
                    result.warnings.append(f"Skipped duplicate CA: {self._get_cn(ca_obj)}")
                    subject_to_refid[ca_obj.subject] = existing.refid
                    if existing.ski:
                        ski_to_refid[existing.ski] = existing.refid
                    continue

            # The parent is the stored CA whose key signed this certificate (flushed batch CAs included)
            caref = relink_parent_caref(x509.load_pem_x509_certificate(ca_obj.raw_pem.encode()), None)

            # Find matching private key
            key_obj = keys.get(id(ca_obj))
            refused = _weak_ca_key(key_obj)
            if refused:
                cn = self._get_cn(ca_obj)
                result.warnings.append(f"Skipped CA '{cn}': {refused}")
                result.warning_details.append({'code': 'ca_key_refused', 'subject': ca_obj.subject, 'reason': refused})
                continue
            prv = self._sealed[id(ca_obj)] if key_obj else None

            # Create CA
            refid = secrets.token_hex(8)
            name, description = (labels or {}).get(id(ca_obj), (None, None))
            ca = CA(
                refid=refid,
                descr=name or self._get_cn(ca_obj),
                description=description,
                tag=tag,
                caref=caref,
                crt=base64.b64encode(ca_obj.raw_pem.encode()).decode(),
                prv=prv,
                subject=ca_obj.subject,
                issuer=ca_obj.issuer,
                serial_number=ca_obj.serial_number,
                ski=ca_obj.ski,
                valid_from=datetime.fromisoformat(ca_obj.not_before.replace('Z', '+00:00')) if ca_obj.not_before else None,
                valid_to=datetime.fromisoformat(ca_obj.not_after.replace('Z', '+00:00')) if ca_obj.not_after else None,
                imported_from="smart_import",
                created_by=username
            )
            # Deleted after its revocation and imported again: still revoked (#343)
            refused = new_ca_refusal(ca)
            if refused:
                result.warnings.append(f"Skipped CA '{self._get_cn(ca_obj)}': {refused}")
                result.warning_details.append({'code': 'ca_key_refused', 'subject': ca_obj.subject, 'reason': refused})
                continue
            result.keys_matched += bool(key_obj)

            db.session.add(ca)
            db.session.flush()
            if ca.serial_number in same_serial:
                same_serial[ca.serial_number].take(ca)

            subject_to_refid[ca_obj.subject] = refid
            if ca_obj.ski:
                ski_to_refid[ca_obj.ski] = refid
            result.cas_imported += 1
            result.imported_ids["cas"].append(ca.id)
            
            # Audit log
            self._log_audit("import_ca", ca.id, ca.descr, username)

        # A child listed before its parent found no parent at creation: relink once the whole batch is stored;
        # a CA completed before its parent of the batch existed as well
        from services.ca import parent_confirmation
        created = CA.query.filter(CA.id.in_(result.imported_ids["cas"])).all()
        unlinked = [ca for ca in created if not ca.caref]
        completed = [(ca, notes, deferred) for ca, notes, deferred in self._completed if not ca.caref]
        for ca in unlinked + [ca for ca, _, _ in completed]:
            ca.caref = relink_parent_caref(x509.load_pem_x509_certificate(base64.b64decode(ca.crt)), None,
                                           exclude_ca_id=ca.id)
        proposed = []
        void = set()
        for ca, notes, deferred in completed:
            texts = [text for _, text in notes]
            void.update(notes[i][0] for i in parent_confirmation.notes_voided_by_batch(ca, texts, deferred, proposed))
        result.warnings[:] = [w for i, w in enumerate(result.warnings) if i not in void]
        # BR 1.1: once every parent is known, in one pass; only a CA that was pending inherits the mode,
        # as complete_external_ca has it. A refusal (CabfRefused) refuses the whole import
        from services.cabf import activation as cabf_activation
        cabf_activation.flow_down_linked(created + [ca for ca, _, deferred in completed if deferred.was_pending])
        db.session.flush()
        result.unverifiable_parents = parent_confirmation.notices([ca for ca in unlinked if not ca.caref] + proposed)
    
    def _complete_pending_ca(self, ca_obj, key_obj, result, username, labels):
        """The CA waiting here for this certificate, once installed on it (#504); None when no
        CA of the caller's write:cas scope waits for its key, or when the certificate is a
        cross-certificate of a CA already holding one. A refusal refuses the import."""
        from auth.ca_scope import ALL, read_scope_of, scope_of
        from services.ca.deferred import Deferred
        from services.import_service import (
            AmbiguousImportTarget, CertificateAlreadyHeld, _record_identity, find_pending_ca_for_certificate,
            install_on_pending_ca, keyless_duplicate_warnings, refused_as_cross_certificate)
        cn = self._get_cn(ca_obj)
        cert = x509.load_pem_x509_certificate(ca_obj.raw_pem.encode(), default_backend())
        try:
            pending = find_pending_ca_for_certificate(
                cert, scope_of('write:cas') if has_request_context() else ALL)
        except AmbiguousImportTarget as e:
            raise _ItemRefused(f"CA '{cn}' not imported: {e}") from e
        if pending is None:
            return None
        # A cross-certificate of a CA holding one is not its renewal: left to the duplicate check
        stored = _record_identity(pending)[0] if pending.crt else None
        if stored is not None and refused_as_cross_certificate(pending, stored, cert):
            return None
        refused = _weak_ca_key(key_obj)
        if refused:
            raise _ItemRefused(f"CA '{cn}' not installed on '{pending.descr}': {refused}")
        had_key, waiting_name = pending.has_private_key, pending.descr
        name, description = (labels or {}).get(id(ca_obj), (None, None))
        deferred = Deferred()
        try:
            _, warnings, _ = install_on_pending_ca(
                pending, ca_obj.raw_pem.encode(), username,
                encrypted_prv=self._sealed[id(ca_obj)] if key_obj is not None else None,
                name=name, description=description, deferred=deferred, refuse_earlier=True)
        except CertificateAlreadyHeld:
            # Installed meanwhile by another request: a duplicate, nothing written, nothing completed
            result.warnings.append(f"Skipped duplicate CA: {cn}")
            return pending
        except FipsRestricted:
            raise
        except ValueError as e:  # the key unreachable, the certificate refused: never a keyless copy instead
            raise _ItemRefused(f"CA '{cn}' not installed on '{waiting_name}': {e}") from e
        self._deferred.append(deferred)
        if key_obj is not None and not had_key:
            result.keys_matched += 1
        result.cas_completed += 1
        result.imported_ids["completed_cas"].append(pending.id)
        result.warnings.append(f"Certificate of CA {cn} installed on '{waiting_name}', which was waiting for it")
        from services.ca.parent_confirmation import PARENT_WARNINGS
        # Each parent warning kept with its position: a homonym's warning of the same text is another entry
        start = len(result.warnings)
        result.warnings.extend(f"CA '{pending.descr}': {w}" for w in warnings)
        self._completed.append((pending, [(start + i, result.warnings[start + i]) for i, w in enumerate(warnings)
                                          if w.startswith(PARENT_WARNINGS)], deferred))
        texts, details = keyless_duplicate_warnings(pending, read_scope_of('read:cas') if has_request_context() else ALL)
        result.warnings.extend(texts)
        result.warning_details.extend(details)
        return pending

    @staticmethod
    def _is_self_signed_record(ca) -> bool:
        cert = _stored_cert(ca)
        return cert is not None and is_self_signed(cert)

    def _attach_cross(self, refid, ca_obj, username):
        """True once *ca_obj* is attached to the CA *refid*; else the CA that has it already, or the
        reason it was not ('' if unknown)."""
        from services.ca import cross_certs
        target = CA.query.filter_by(refid=refid).first() if refid else None
        if target is None:
            return ''
        try:
            cert = x509.load_pem_x509_certificate(ca_obj.raw_pem.encode(), default_backend())
            row, _ = cross_certs.attach_certificate(target, cert, username, commit=False)
        except cross_certs.CrossCertError as e:
            return e.holder or e.message
        self._attached_cross.append((target, row))
        return True

    def _note_held(self, result, ca_obj, holder):
        """Report *ca_obj*, a certificate the CA *holder* has already."""
        result.warnings.append(f"Already held by CA '{holder.descr}': {self._get_cn(ca_obj)} issued by "
                               f"{self._get_cn(ca_obj, issuer=True)}")
        result.warning_details.append({
            'code': 'cross_certificate_held', 'subject': ca_obj.subject, 'issuer': ca_obj.issuer})

    def _cross_counterpart(self, ca_obj: ParsedObject, bundle_roots: List[ParsedObject]) -> Optional[str]:
        """Refid (or '') of the self-signed CA whose key *ca_obj* cross-certifies, else None.

        Looked up in the bundle's own roots, then among stored CAs sharing the SKI.
        """
        if ca_obj.is_self_signed or not ca_obj.ski:
            return None
        try:
            mine = x509.load_pem_x509_certificate(ca_obj.raw_pem.encode(), default_backend())
            wanted = _spki_der(mine)
            for root in bundle_roots:
                if root.ski == ca_obj.ski and root.subject == ca_obj.subject and _spki_der(
                        x509.load_pem_x509_certificate(root.raw_pem.encode(), default_backend())) == wanted:
                    return ''
            for stored in CA.query.filter_by(ski=ca_obj.ski).order_by(CA.id).all():
                cert = _stored_cert(stored)
                if cert is not None and is_self_signed(cert) and _spki_der(cert) == wanted:
                    return stored.refid
        except Exception:
            return None
        return None

    def _import_certificates(
        self,
        objects: List[ParsedObject],
        chains: List[ChainInfo],
        matching: Dict,
        result: ImportResult,
        desc_prefix: str,
        username: str,
        skip_duplicates: bool
    ):
        """Import leaf certificates: each `WRITTEN_TOGETHER` of them is read, judged, then stored in one insert"""
        from functools import lru_cache
        from services.import_service import pending_csrs_by_key

        # Get leaf certificates (not CAs)
        cert_objects = [o for o in objects if o.type == ObjectType.CERTIFICATE and not _is_ca_import_target(o)]
        
        if not cert_objects:
            return
        keys = KeyMatcher.keys_by_object(objects, matching)
        candidates = lru_cache(maxsize=None)(signing_ca_candidates)
        pending = pending_csrs_by_key()
        by_serial: Dict = {}
        for start in range(0, len(cert_objects), WRITTEN_TOGETHER):
            give_turn()
            self._import_certificates_together(cert_objects[start:start + WRITTEN_TOGETHER], keys, candidates,
                                               pending, by_serial, result, username, skip_duplicates)

    def _import_certificates_together(self, cert_objects, keys, candidates, pending, by_serial, result, username,
                                      skip_duplicates):
        """One read of what the serials of *cert_objects* already name, kept in *by_serial* for the whole import,
        then one insert of the rows to store."""
        from models import RevokedSerial
        from services.cert.issued_lookup import apply_persisted_revocation
        from services.smart_import.validator import SameSerial, find_existing_cert_by_identity
        from utils.serial_format import canonical_serial

        serials = {canonical_serial(o.serial_number) for o in cert_objects if o.serial_number}
        self._read_serials(serials - by_serial.keys(), by_serial)
        recorded = {serial for (serial,) in db.session.query(RevokedSerial.serial_number).filter(
            RevokedSerial.serial_number.in_(serials)).distinct()}

        stored, new = [], []
        for cert_obj in cert_objects:
            serial = canonical_serial(cert_obj.serial_number)
            same_serial = by_serial.setdefault(serial, SameSerial())
            # Check duplicate via (serial_number, issuer) + SHA-256 fingerprint (#85)
            if skip_duplicates and find_existing_cert_by_identity(
                    Certificate, cert_obj.serial_number, cert_obj.issuer, cert_obj.raw_pem, same_serial):
                result.warnings.append(f"Skipped duplicate certificate: {self._get_cn(cert_obj)}")
                continue

            # The issuing CA is the stored one whose key signed it, found by AKI then DN
            caref = None
            try:
                ca = signing_ca_for(x509.load_pem_x509_certificate(cert_obj.raw_pem.encode()), candidates)
                caref = ca.refid if ca else None
            except ValueError:
                pass

            # The unique (caref, serial_number) index holds whatever skip_duplicates says
            if caref and serial and caref in same_serial.carefs:
                result.warnings.append(f"Skipped certificate {self._get_cn(cert_obj)}: "
                                       f"serial {cert_obj.serial_number} {Certificate.DUPLICATE_SERIAL}")
                continue

            key_obj = keys.get(id(cert_obj))
            result.keys_matched += bool(key_obj)

            # A certificate issued elsewhere for a CSR pending here completes
            # that record, which keeps its private key (#341)
            completed = self._complete_pending_csr(
                cert_obj, caref, key_obj.raw_pem.encode() if key_obj else None, username, pending)
            if completed is not None:
                if completed.prv and key_obj is None:
                    result.keys_matched += 1
                same_serial.take(completed)
                stored.append(("certificate_imported", completed))
                result.warnings.append(
                    f"Certificate {self._get_cn(cert_obj)} attached to its pending CSR"
                )
                continue

            row = self._rows[id(cert_obj)]
            row.caref = caref
            if serial in recorded:
                apply_persisted_revocation(row)
            same_serial.take(row)
            new.append(row)
            stored.append(("import_certificate", row))

        db.session.add_all(new)
        db.session.flush()
        for action, row in stored:
            result.certificates_imported += 1
            result.imported_ids["certificates"].append(row.id)
            # Staged, not committed: it rides the bundle's own commit
            self._log_audit(action, row.id, row.descr, username)

    @staticmethod
    def _read_serials(serials, by_serial) -> None:
        from services.smart_import.validator import SameSerial
        for serial in serials:
            by_serial[serial] = SameSerial()
        for row in Certificate.query.filter(Certificate.serial_number.in_(serials)).order_by(Certificate.id):
            by_serial[row.serial_number].take(row)

    def _prepare(self, objects, matching, username, import_cas, import_certs, import_csrs):
        """Encrypt the keys and build the rows of the certificates and requests to import, nothing written:
        the other requests run in between."""
        self._sealed, self._rows = {}, {}
        keys = KeyMatcher.keys_by_object(objects, matching)
        for obj in objects:
            is_ca = obj.type == ObjectType.CERTIFICATE and _is_ca_import_target(obj)
            wanted = import_cas if is_ca else {ObjectType.CERTIFICATE: import_certs,
                                               ObjectType.CSR: import_csrs}.get(obj.type)
            if not wanted:
                continue
            give_turn()
            key_obj = keys.get(id(obj))
            prv = self._sealed[id(obj)] = _encrypt_prv(key_obj.raw_pem) if key_obj else None
            if not is_ca:
                build = self._certificate_row if obj.type == ObjectType.CERTIFICATE else self._csr_row
                self._rows[id(obj)] = build(obj, prv, username)

    def _certificate_row(self, cert_obj, prv, username) -> Certificate:
        """The row of a leaf certificate, its issuing CA left to the write."""
        # Extract CN for subject_cn
        cn = self._get_cn(cert_obj)
        if not cn or cn == "Unknown":
            cn = cert_obj.san_dns[0] if cert_obj.san_dns else None
        return Certificate(
            refid=secrets.token_urlsafe(16),
            descr=cn or 'Certificate',
            crt=base64.b64encode(cert_obj.raw_pem.encode()).decode(),
            prv=prv,
            cert_type="server_cert",
            subject=cert_obj.subject,
            subject_cn=cn,
            issuer=cert_obj.issuer,
            serial_number=cert_obj.serial_number,
            aki=cert_obj.aki,
            ski=cert_obj.ski,
            valid_from=datetime.fromisoformat(cert_obj.not_before.replace('Z', '+00:00')) if cert_obj.not_before else None,
            valid_to=datetime.fromisoformat(cert_obj.not_after.replace('Z', '+00:00')) if cert_obj.not_after else None,
            san_dns=json.dumps(cert_obj.san_dns) if cert_obj.san_dns else None,
            san_ip=json.dumps(cert_obj.san_ip) if cert_obj.san_ip else None,
            san_email=json.dumps(cert_obj.san_email) if cert_obj.san_email else None,
            san_uri=json.dumps(cert_obj.san_uri) if cert_obj.san_uri else None,
            source="import",
            imported_from="smart_import",
            created_by=username
        )

    def _csr_row(self, csr_obj, prv, username) -> Certificate:
        """The row of a request, without a certificate."""
        cn = self._get_cn(csr_obj)
        if not cn or cn == "Unknown":
            cn = csr_obj.san_dns[0] if csr_obj.san_dns else "CSR"
        return Certificate(
            refid=secrets.token_urlsafe(16),
            descr=cn,
            csr=base64.b64encode(csr_obj.raw_pem.encode()).decode(),
            prv=prv,
            cert_type="server_cert",
            subject=csr_obj.subject,
            subject_cn=cn,
            san_dns=json.dumps(csr_obj.san_dns) if csr_obj.san_dns else None,
            san_ip=json.dumps(csr_obj.san_ip) if csr_obj.san_ip else None,
            san_email=json.dumps(csr_obj.san_email) if csr_obj.san_email else None,
            san_uri=json.dumps(csr_obj.san_uri) if csr_obj.san_uri else None,
            source="import",
            imported_from="smart_import",
            created_by=username
        )

    def _import_csrs(
        self,
        objects: List[ParsedObject],
        matching: Dict,
        result: ImportResult,
        desc_prefix: str,
        username: str
    ):
        """Import CSRs"""
        csr_objects = [o for o in objects if o.type == ObjectType.CSR]
        keys = KeyMatcher.keys_by_object(objects, matching)
        for start in range(0, len(csr_objects), WRITTEN_TOGETHER):
            give_turn()
            together = csr_objects[start:start + WRITTEN_TOGETHER]
            rows = [self._rows[id(o)] for o in together]
            db.session.add_all(rows)
            db.session.flush()
            result.keys_matched += sum(id(o) in keys for o in together)
            result.csrs_imported += len(rows)
            for row in rows:
                result.imported_ids["csrs"].append(row.id)
                self._log_audit("import_csr", row.id, row.descr, username)

    def _complete_pending_csr(self, cert_obj: ParsedObject, caref, key_pem, username: str, waiting: Dict):
        """The pending CSR record this certificate completes, or None; it leaves *waiting*
        (``pending_csrs_by_key``)."""
        from cryptography import x509
        from cryptography.hazmat.backends import default_backend
        from services.import_service import find_pending_csr_for_certificate
        from services.cert_service import CertificateService
        try:
            cert = x509.load_pem_x509_certificate(cert_obj.raw_pem.encode(), default_backend())
        except Exception:
            return None
        pending = find_pending_csr_for_certificate(cert, waiting)
        if pending is None:
            return None
        for records in waiting.values():
            if pending in records:
                records.remove(pending)
        # The caller commits the whole bundle at once
        return CertificateService.complete_external_csr(
            pending, cert, cert_obj.raw_pem.encode(),
            caref=caref, key_pem=key_pem, username=username, commit=False,
        )

    def _get_cn(self, obj: ParsedObject, issuer: bool = False) -> str:
        """The most specific CN the parser read on the subject (or issuer), else "Unknown".
        A CN present but empty stays ''."""
        cn = obj.issuer_cn if issuer else obj.subject_cn
        return "Unknown" if cn is None else cn

    def _log_audit(self, action: str, resource_id: int, resource_name: str,
                   username: str, details: str = None):
        """Note an audit entry; `_stage_audit` stages them just before the commit.

        Staged rather than written through `AuditService.log_action`, which
        commits: the import is one transaction on purpose. Staged last because
        appending to the chain holds its lock until the commit.
        """
        self._pending_audit.append(dict(
            action=action,
            resource_type=("certificate"
                           if "csr" in action or "certificate" in action
                           else "ca"),
            resource_id=str(resource_id),
            resource_name=resource_name,
            details=details,
            username=username,
            success=True,
        ))

    def _stage_audit(self):
        from services.audit.staging import stage_audit_entries

        pending, self._pending_audit = self._pending_audit, []
        for start in range(0, len(pending), WRITTEN_TOGETHER):
            give_turn()
            stage_audit_entries(pending[start:start + WRITTEN_TOGETHER])
