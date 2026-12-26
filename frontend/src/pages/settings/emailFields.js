/** The e-mail settings between the names of their route and those of the form's fields. */
import { changedBody } from '../../hooks/useSaveParts'
import { smtpSentProvider } from '../../lib/secretTarget'

export const MASKED = '********'

export function readEmail(api = {}) {
  return {
    smtp_host: api.smtp_host,
    smtp_port: api.smtp_port,
    smtp_username: api.smtp_username,
    smtp_password: api.smtp_password,
    // Left undefined when the API said nothing, so a save does not overwrite it
    smtp_security: api.smtp_security ?? (api.smtp_tls == null ? undefined : (api.smtp_tls ? 'starttls' : 'none')),
    smtp_from_email: api.from_email,
    smtp_from_name: api.from_name,
    smtp_content_type: api.smtp_content_type || 'html',
    // Authentication off is said apart from the stored method (#322)
    smtp_auth_method: api.smtp_auth === false ? 'none' : (api.smtp_auth_method || 'password'),
    // As stored: the form shows Google for an empty one, a save sends it back untouched
    smtp_oauth_provider: api.smtp_oauth_provider ?? '',
    smtp_oauth_tenant_id: api.smtp_oauth_tenant_id || '',
    smtp_oauth_client_id: api.smtp_oauth_client_id || '',
    smtp_oauth_client_secret: api.has_oauth_client_secret ? MASKED : '',
    has_oauth_client_secret: api.has_oauth_client_secret,
    has_oauth_refresh_token: api.has_oauth_refresh_token,
    smtp_oauth_authorize_url: api.smtp_oauth_authorize_url || '',
    smtp_oauth_token_url: api.smtp_oauth_token_url || '',
    smtp_oauth_scope: api.smtp_oauth_scope || '',
    smtp_oauth_redirect_uri: api.smtp_oauth_redirect_uri || '',
  }
}

/** What a save sends: the settings changed, and the server on, which this form has no switch for. */
export const emailBody = (draft, saved, mayMoveTarget) => (
  { ...changedBody(written(draft, saved, mayMoveTarget), written(saved, saved, false)), enabled: true })

function written(draft, saved, mayMoveTarget) {
  const secret = draft.smtp_oauth_client_secret
  return {
    smtp_host: draft.smtp_host,
    smtp_port: draft.smtp_port,
    smtp_username: draft.smtp_auth_method !== 'none' ? draft.smtp_username : '',
    smtp_password: draft.smtp_auth_method === 'password' ? draft.smtp_password : '',
    smtp_security: draft.smtp_security,
    smtp_auth: draft.smtp_auth_method !== 'none',
    smtp_content_type: draft.smtp_content_type || 'html',
    from_email: draft.smtp_from_email,
    from_name: draft.smtp_from_name,
    smtp_auth_method: draft.smtp_auth_method,
    // The provider the check of the stored secret compared against
    smtp_oauth_provider: smtpSentProvider(saved, draft, mayMoveTarget),
    smtp_oauth_tenant_id: draft.smtp_oauth_tenant_id,
    smtp_oauth_client_id: draft.smtp_oauth_client_id,
    ...(secret && secret !== MASKED ? { smtp_oauth_client_secret: secret } : {}),
    smtp_oauth_authorize_url: draft.smtp_oauth_authorize_url,
    smtp_oauth_token_url: draft.smtp_oauth_token_url,
    smtp_oauth_scope: draft.smtp_oauth_scope,
    smtp_oauth_redirect_uri: draft.smtp_oauth_redirect_uri,
  }
}
