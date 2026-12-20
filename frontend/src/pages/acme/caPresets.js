/**
 * Public ACME CAs an upstream account is created for, Let's Encrypt production first (the default).
 * The Let's Encrypt URLs are the model's (backend/models/acme_client_account.py), a test compares them.
 * `eab`: the CA requires External Account Binding; `token`: HARICA's URL carries the account's token.
 */

export const LE_PRODUCTION_URL = 'https://acme-v02.api.letsencrypt.org/directory'
export const LE_STAGING_URL = 'https://acme-staging-v02.api.letsencrypt.org/directory'

const HARICA_URL = /^https:\/\/acme-v02\.harica\.gr\/acme\/([^/\s]+)\/directory\/?$/
const HARICA_TOKEN = /^[A-Za-z0-9._~-]+$/

export const ACME_CA_PRESETS = [
  { id: 'letsencrypt', name: "Let's Encrypt (production)", directoryUrl: LE_PRODUCTION_URL, eab: false },
  { id: 'letsencrypt-staging', name: "Let's Encrypt (staging)", directoryUrl: LE_STAGING_URL, eab: false },
  { id: 'zerossl', name: 'ZeroSSL', directoryUrl: 'https://acme.zerossl.com/v2/DV90', eab: true },
  { id: 'gts', name: 'Google Trust Services', directoryUrl: 'https://dv.acme-v02.api.pki.goog/directory', eab: true },
  { id: 'harica', name: 'HARICA', directoryUrl: null, token: true, eab: true },
  { id: 'other', name: null, directoryUrl: null, custom: true, eab: false },
]

export const DEFAULT_CA_PRESET = 'letsencrypt'

export const caPreset = (id) => ACME_CA_PRESETS.find((p) => p.id === id) || ACME_CA_PRESETS[0]

/** HARICA's directory from the token, or from the whole URL pasted from its CertManager; null when neither. */
export function haricaDirectoryUrl(input) {
  const value = String(input || '').trim()
  const pasted = value.match(HARICA_URL)
  if (pasted) return `https://acme-v02.harica.gr/acme/${pasted[1]}/directory`
  return HARICA_TOKEN.test(value) ? `https://acme-v02.harica.gr/acme/${value}/directory` : null
}

/** The directory URL a preset gives with what was typed (HARICA's token, another CA's URL); null while incomplete. */
export function presetDirectoryUrl(preset, { token = '', url = '' } = {}) {
  if (preset.token) return haricaDirectoryUrl(token)
  if (preset.custom) {
    const typed = String(url || '').trim()
    return /^https:\/\/[^/\s]+/.test(typed) ? typed : null
  }
  return preset.directoryUrl
}
