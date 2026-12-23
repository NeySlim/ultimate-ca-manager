"""RBAC restore methods mixin for BackupService.

Each section is applied through `apply_columns`, from the manifest the export
was written from, so a column added to one of these models comes back without
anyone having to remember this file exists. The hand-written lists were
already behind: a certificate template came back without its EKU or its key
size, a trusted certificate without its validity dates, and a group without
the columns added after the list was written.

`plan` is what turns a reference into the row it names *here*. None of these
sections declares one, so nothing is ever resolved and an empty plan answers
everything `apply_columns` asks; the parameter is there so the restore can
hand its own down the day one of them does.
"""
import json
import logging
from typing import Any, Dict, Optional

from auth.permissions import (
    BUILTIN_PARENT_REVISION, CUSTOM_ROLE_GRANTABLE_PERMISSIONS, SSH_CA_SCOPES_REVISION, normalize_permission,
    with_ssh_ca_scopes,
)
from models import db

from .export_generic import REFERENCE_SUFFIX
from .restore import RestorePlan
from .restore.apply import apply_columns

logger = logging.getLogger(__name__)

# Sections whose rows carry a `permissions` list (JSON text for API keys).
_PERMISSION_SECTIONS = ('groups', 'custom_roles', 'api_keys')


def _archived_revision(backup_data: Dict[str, Any]) -> int:
    metadata = backup_data.get('metadata')
    revision = metadata.get('permissions_revision', 0) if isinstance(metadata, dict) else 0
    return revision if isinstance(revision, int) and not isinstance(revision, bool) else 0


def upgrade_archived_permissions(backup_data: Dict[str, Any]) -> int:
    """Grant an older archive's SSH scopes their ssh_cas twin, as migration 116 did.

    Returns the number of rows widened; a current archive is left as it is.
    """
    if _archived_revision(backup_data) >= SSH_CA_SCOPES_REVISION:
        return 0
    widened = 0
    for section in _PERMISSION_SECTIONS:
        for row in backup_data.get(section) or []:
            raw = row.get('permissions') if isinstance(row, dict) else None
            try:
                perms = json.loads(raw) if isinstance(raw, str) else raw
            except ValueError:
                continue
            if not isinstance(perms, list):
                continue
            upgraded = with_ssh_ca_scopes(perms)
            if any(p not in perms for p in upgraded):
                row['permissions'] = json.dumps(upgraded) if isinstance(raw, str) else upgraded
                widened += 1
    return widened


def detach_archived_builtin_children(backup_data: Dict[str, Any]) -> int:
    """Roles an older archive keeps under a built-in one, as step 206 left those of the database
    (#516): they hold what the parent's stored row gave them, and have no parent.

    The row read is the archive's, else the one here. Returns the number of roles rewritten."""
    if _archived_revision(backup_data) >= BUILTIN_PARENT_REVISION:
        return 0
    from models.group import permission_list
    from models.rbac import CustomRole
    archived = {row['name']: row for row in backup_data.get('custom_roles') or []
                if isinstance(row, dict) and isinstance(row.get('name'), str)}

    def stored(name):
        """(is_system, permissions, parent name) of a role once the archive is restored."""
        row, here = archived.get(name), CustomRole.query.filter_by(name=name).first()
        if row is None:
            return (False, [], None) if here is None else (
                bool(here.is_system), here.permissions, here.parent.name if here.parent else None)
        # A column the archive does not name stays as it is here
        return (bool(row.get('is_system', here.is_system if here else False)),
                row.get('permissions', here.permissions if here else []), _archived_parent(row))

    drawn = {}
    for name, row in archived.items():
        parent = _archived_parent(row)
        if stored(name)[0] or parent is None or not stored(parent)[0]:
            continue
        permissions, seen = [], {name}
        while parent is not None and parent not in seen:
            seen.add(parent)
            _, given, above = stored(parent)
            permissions += given if isinstance(given, list) else []
            parent = above
        drawn[name] = [normalize_permission(p) for p in permissions]
    grantable = set(CUSTOM_ROLE_GRANTABLE_PERMISSIONS)
    for name, permissions in drawn.items():
        row = archived[name]
        own = stored(name)[1]
        own = own if isinstance(own, list) else []
        held = {normalize_permission(p) for p in own if isinstance(p, str)}
        added = [p for p in dict.fromkeys(permissions) if p in grantable and p not in held]
        if added:
            row['permissions'] = own + added
            scoped = permission_list(row.get('scoped_permissions'))
            # Held on every CA now: no longer limited to some (read:cas under write:cas: fold_archived_read_cas)
            row['scoped_permissions'] = [p for p in scoped if normalize_permission(p) not in held | set(added)] or None
        row['inherits_from'] = row[f'inherits_from{REFERENCE_SUFFIX}'] = None
    return len(drawn)


def _archived_parent(row):
    """The name an archived role gives its parent; None when it names none (the link is then left empty)."""
    reference = row.get(f'inherits_from{REFERENCE_SUFFIX}')
    name = reference.get('name') if isinstance(reference, dict) else None
    return name if isinstance(name, str) else None


def fold_archived_read_cas(backup_data: Dict[str, Any]) -> int:
    """Roles and groups of the archive stored as their writes store them (#504): a read:cas limited
    beside write:cas is held on every CA. Returns the number of rows rewritten; idempotent."""
    from models.group import permission_list
    from services.rbac_scope import fold_read_cas
    folded = 0
    for section in ('groups', 'custom_roles'):
        for row in backup_data.get(section) or []:
            if not isinstance(row, dict):
                continue
            moved = fold_read_cas(permission_list(row.get('permissions')),
                                  permission_list(row.get('scoped_permissions')))
            if moved is None:
                continue
            # Written back in the form read: a list stays a list, JSON text stays text
            for column, value in zip(('permissions', 'scoped_permissions'), moved):
                row[column] = json.dumps(value) if isinstance(row.get(column), str) else value
            folded += 1
    return folded


def _restore_nested_member(group, member: Any, plan) -> None:
    """A membership an older archive nests in its group names its user by number alone: listed, not placed."""
    member = member if isinstance(member, dict) else {}
    plan.left_out.append(
        f"groups {group.name}: the member user number {member.get('user_id')!r} was left out, "
        "an archive older than 2.230 names it by a number from another database")
    logger.warning("Restore: %s", plan.left_out[-1])


def restore_nested_webauthn(backup_data: Dict[str, Any], plan) -> int:
    """WebAuthn keys an older archive nests in their user. Returns the number applied."""
    import base64
    import binascii

    from models import User
    from models.webauthn import WebAuthnCredential

    if 'webauthn_credentials' in backup_data:
        return 0    # the flat section is the one to apply
    applied = 0
    for user_data in backup_data.get('users') or []:
        nested = user_data.get('webauthn_credentials') if isinstance(user_data, dict) else None
        if not nested:
            continue
        user = User.query.filter_by(username=user_data.get('username')).first()
        for position, credential in enumerate(nested):
            where = f"users {user_data.get('username')}: WebAuthn key {position}"
            try:
                credential_id = base64.b64decode(credential.get('credential_id') or '', validate=True)
                public_key = base64.b64decode(credential.get('public_key') or '', validate=True)
            except (AttributeError, binascii.Error, ValueError):
                credential_id = public_key = b''
            if user is None or not credential_id or not public_key:
                plan.left_out.append(f"{where} was left out: it cannot be read")
                logger.warning("Restore: %s", plan.left_out[-1])
                continue
            row = WebAuthnCredential.query.filter_by(credential_id=credential_id).first()
            if row is not None and row.user_id != user.id:
                plan.left_out.append(f"{where} was left out: another account holds it here")
                logger.warning("Restore: %s", plan.left_out[-1])
                continue
            if row is None:
                row = WebAuthnCredential(user_id=user.id, credential_id=credential_id,
                                         public_key=public_key)
                db.session.add(row)
            row.public_key = public_key
            row.sign_count = int(credential.get('sign_count') or 0)
            row.name = credential.get('name')
            row.aaguid = credential.get('aaguid')
            applied += 1
    return applied


def _drop_target_scope(holder, scope_model, column, archived) -> None:
    """The archive's scope replaces the one a merged role or group holds here, never joins it
    (#464): its CA rows go, and its limited permissions are the archive's (none before 3.5)."""
    scope_model.query.filter(getattr(scope_model, column) == holder.id).delete(synchronize_session=False)
    holder.scoped_permissions = archived.get('scoped_permissions')


class RestoreRbacMixin:
    def _restore_groups(self, backup_data: Dict, results: Dict,
                        plan: Optional[RestorePlan] = None) -> None:
        """Restore groups from backup data.

        The nested `members` are not a column of the group: they are the
        `group_members` section, mirrored inside their group for archives
        written before it existed. They stay hand-written here so such an
        archive still restores its memberships; a current archive carries the
        flat section and the manifest-driven pass applies it.

        A member is found by its username. One named by the source's user
        number alone is left out with a warning: that number is another
        account's here.
        """
        from models.ca_scope import GroupCAScope
        from models.group import Group
        plan = plan if plan is not None else RestorePlan()
        nested = 'group_members' not in backup_data
        for grp_data in backup_data.get('groups', []):
            group = Group.query.filter_by(name=grp_data['name']).first()
            created = group is None
            if created:
                group = Group(name=grp_data['name'])
                db.session.add(group)
            else:
                _drop_target_scope(group, GroupCAScope, 'group_id', grp_data)
            apply_columns(group, 'groups', grp_data, plan)
            if created:
                db.session.flush()   # the members below need the group's id

            if nested:
                for m_data in grp_data.get('members') or []:
                    _restore_nested_member(group, m_data, plan)
            results['groups'] += 1

    def _restore_custom_roles(self, backup_data: Dict, results: Dict,
                              plan: Optional[RestorePlan] = None) -> None:
        """Restore custom roles from backup data.

        A role can be built on another role, which is a number: the restored
        role inherited from whichever role happened to hold it here. It is a
        reference now, and the roles of this same archive are indexed again
        before the first one is written, since a role may inherit from one
        the restore is creating a few rows earlier.
        """
        from models.ca_scope import CustomRoleCAScope
        from models.rbac import CustomRole
        from .restore_extended import reindex_reference_targets

        plan = plan if plan is not None else RestorePlan.build(backup_data)
        for role_data in backup_data.get('custom_roles', []):
            role = CustomRole.query.filter_by(name=role_data['name']).first()
            if role is None:
                role = CustomRole(name=role_data['name'])   # NOT NULL
                db.session.add(role)
            else:
                _drop_target_scope(role, CustomRoleCAScope, 'role_id', role_data)
            apply_columns(role, 'custom_roles', role_data, plan)
            results['custom_roles'] += 1
        # The roles now exist, so a role built on one of them can be placed.
        reindex_reference_targets('custom_roles', plan)
        for role_data in backup_data.get('custom_roles', []):
            if role_data.get('inherits_from') is None:
                continue
            role = CustomRole.query.filter_by(name=role_data['name']).first()
            if role is not None:
                role.inherits_from = plan.resolve(
                    'custom_roles', role_data, 'inherits_from')

    def _restore_templates(self, backup_data: Dict, results: Dict,
                           plan: Optional[RestorePlan] = None) -> None:
        """Restore certificate templates from backup data.

        Ten columns were applied out of a model that holds far more, so a
        restored template kept the target's key size, EKU, SANs and policy
        while carrying the archive's name.
        """
        from models.certificate_template import CertificateTemplate as CT
        plan = plan if plan is not None else RestorePlan()
        for t_data in backup_data.get('certificate_templates', []):
            template = CT.query.filter_by(name=t_data['name']).first()
            if template is None:
                # name, template_type and extensions_template are NOT NULL
                template = CT(
                    name=t_data['name'],
                    template_type=t_data.get('template_type') or 'custom',
                    extensions_template=t_data.get('extensions_template') or '{}')
                db.session.add(template)
            apply_columns(template, 'certificate_templates', t_data, plan)
            results['certificate_templates'] += 1

    def _restore_truststore(self, backup_data: Dict, results: Dict,
                            plan: Optional[RestorePlan] = None) -> None:
        """Restore trusted certificates from backup data.

        An existing entry had five columns written onto it, so it kept the
        target's subject, issuer, serial and validity dates while holding the
        archive's PEM: a row describing a certificate it was not.
        """
        from models.truststore import TrustedCertificate
        from utils.trust_pem import first_fingerprint, removal_warning, stored_without_key
        plan = plan if plan is not None else RestorePlan()
        removed = results.setdefault('truststore_private_keys_removed', [])
        for tc_data in backup_data.get('trusted_certificates', []):
            # An archive of 2.x or of a row written directly may carry a key: never restored
            pem, keyed = stored_without_key(tc_data.get('certificate_pem'))
            if keyed:
                tc_data = {**tc_data, 'certificate_pem': pem}
            trusted = TrustedCertificate.query.filter_by(
                fingerprint_sha256=tc_data['fingerprint_sha256']
            ).first()
            if trusted is None:
                # name, certificate_pem and fingerprint_sha256 are NOT NULL
                trusted = TrustedCertificate(
                    fingerprint_sha256=tc_data['fingerprint_sha256'],
                    name=tc_data.get('name') or '',
                    certificate_pem=tc_data.get('certificate_pem') or '')
                db.session.add(trusted)
            apply_columns(trusted, 'trusted_certificates', tc_data, plan)
            results['trusted_certificates'] += 1
            if keyed:
                db.session.flush()
                fingerprint = first_fingerprint(pem) or trusted.fingerprint_sha256
                removed.append({'id': trusted.id, 'name': trusted.name, 'fingerprint_sha256': fingerprint})
                plan.warnings.append(removal_warning(trusted.id, trusted.name, fingerprint))
