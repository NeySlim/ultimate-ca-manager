from services.audit import AuditService, audit_log, audit_event  # noqa: F401

# Webhook audit actions (issues #116, #526).
# These are free-form strings consumed by AuditService.log_action(action=...).
#   webhook.auth_configured     — auth_type changed from 'none' to a live type
#   webhook.auth_disabled       — auth_type changed back to 'none'
#   webhook.auth_token_rotated  — token replaced on an existing auth config
#   webhook.auth_token_invalid  — update refused: its auth fields were not valid
#   webhook.payload_template_set     — payload template set or replaced (its length, not its text)
#   webhook.payload_template_removed — payload template removed
