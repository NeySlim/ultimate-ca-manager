// The server's refusal of the Basic credentials, by details.reason: the field it names and its words
export const BASIC_REFUSALS = { est_password_required: ['password', 'est.passwordRequired'], est_username_invalid: ['username', 'est.usernameColon'] }
// Basic is only evaluated with a password: a username (or the empty one allowed) is not saved without one;
// a state already saved so is left as it is while these fields do not change (RFC 7617 §2: no colon)
export function basicProblems(draft, config) {
  const username = (draft.username || '').trim()
  const savedUsername = (config.username || '').trim()
  if (username !== savedUsername && username.includes(':')) return { username: 'est.usernameColon' }
  const changed = username !== savedUsername || Boolean(draft.password)
  if (changed && (username || config.allow_empty_username) && !(draft.password || config.password_set)) return { password: 'est.passwordRequired' }
  return {}
}
