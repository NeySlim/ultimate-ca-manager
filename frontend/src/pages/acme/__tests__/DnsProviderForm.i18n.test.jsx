/** The credential fields of a DNS provider read their label and help from client keys, the server text as fallback. */
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { describe, it, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'

const fr = JSON.parse(readFileSync(join(__dirname, '..', '..', '..', 'i18n', 'locales', 'fr.json'), 'utf8'))
const lookup = (key) => key.split('.').reduce((o, k) => (o == null ? o : o[k]), fr)

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key, opts) => lookup(key) ?? opts?.defaultValue ?? key, i18n: { language: 'fr' } }),
}))
vi.mock('../../../contexts', () => ({ useNotification: () => ({ showWarning: vi.fn() }) }))

import { DnsProviderFields } from '../DnsProviderForm'

const types = [
  { type: 'cloudflare', name: 'Cloudflare', credentials_schema: [
    { name: 'api_token', label: 'API Token', type: 'password', help: 'Recommended. Create at dash.cloudflare.com/profile/api-tokens' },
  ] },
  { type: 'newcomer', name: 'Newcomer', credentials_schema: [
    { name: 'key', label: 'Server only label', type: 'text', help: 'Server only help' },
  ] },
]
const renderFields = (type) => render(
  <DnsProviderFields formData={{ name: 'x', provider_type: type, credentials: {}, is_default: false }}
    setFormData={() => {}} providerTypes={types} />,
)

describe('DnsProviderFields translation', () => {
  it('shows the French label and help of cloudflare.api_token', () => {
    renderFields('cloudflare')
    expect(screen.getByText('Jeton d’API')).toBeInTheDocument()
    expect(screen.getByText('Recommandé. À créer sur dash.cloudflare.com/profile/api-tokens')).toBeInTheDocument()
    expect(screen.queryByText('API Token')).toBeNull()
  })

  it('falls back to the server text for a field with no key', () => {
    renderFields('newcomer')
    expect(screen.getByText('Server only label')).toBeInTheDocument()
    expect(screen.getByText('Server only help')).toBeInTheDocument()
  })
})
