"""What an audit entry says of a change: each field that changed, before and after. Never given a secret."""
import json


def _shown(value):
    if value is None or value == '' or value == []:
        return 'none'
    if isinstance(value, bool):
        return 'yes' if value else 'no'
    return value if isinstance(value, str) else json.dumps(value, sort_keys=True)


def _difference(before, after):
    if all(isinstance(v, (list, tuple)) and all(isinstance(i, str) for i in v) for v in (before, after)):
        moved = [f'+{i}' for i in after if i not in before] + [f'-{i}' for i in before if i not in after]
        if moved:
            return ', '.join(moved)
    return f'{_shown(before)} -> {_shown(after)}'


def changes(before: dict, after: dict) -> str:
    """``role: operator -> auditor; permissions: +read:cas, -write:cas``; 'no change' when nothing did."""
    told = [f'{field}: {_difference(before.get(field), after.get(field))}'
            for field in dict.fromkeys((*before, *after)) if before.get(field) != after.get(field)]
    return '; '.join(told) or 'no change'


def content(state: dict) -> str:
    """The fields of *state* that say something."""
    return '; '.join(f'{field}: {_shown(value)}' for field, value in state.items() if _shown(value) != 'none')


def user_state(user) -> dict:
    role = user.custom_role
    return {'role': user.role, 'custom role': role.name if role is not None else None, 'active': bool(user.active),
            'email': user.email, 'full name': user.full_name, '2FA exemption': bool(user.totp_exempt)}


def policy_state(policy) -> dict:
    from models import CA, CertificateTemplate, db
    from models.group import Group

    def named(model, row_id, column):
        row = db.session.get(model, row_id) if row_id is not None else None
        return f'{getattr(row, column)} (#{row_id})' if row is not None else (f'#{row_id}' if row_id is not None else None)
    return {
        'name': policy.name, 'description': policy.description, 'active': bool(policy.is_active),
        'CA': named(CA, policy.ca_id, 'descr'), 'template': named(CertificateTemplate, policy.template_id, 'name'),
        'operations': list(policy.get_operations()), 'requires approval': bool(policy.requires_approval),
        'approval group': named(Group, policy.approval_group_id, 'name'), 'approvals': policy.min_approvers,
        'ACME renewal without approval': bool(policy.acme_renewal_without_approval),
        'notify on violation': bool(policy.notify_on_violation), 'priority': policy.priority,
        'notified': json.loads(policy.notification_emails or '[]'),
        **{f'rule {key}': value for key, value in (policy.get_rules() or {}).items()}}
