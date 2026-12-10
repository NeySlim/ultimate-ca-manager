/**
 * The mTLS trusted CA is the trust anchor of client certificates: its picker lists
 * every CA with a certificate that is not revoked, keyless or offline included,
 * and keeps the saved one visible (#426).
 */
import { describe, it, expect, vi } from 'vitest'
import { render, screen, within } from '@testing-library/react'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key, opts) => (key === 'cas.level.option' ? opts.name : opts?.count !== undefined ? `${key}:${opts.count}` : key) }),
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))
import SecuritySection from '../SecuritySection'

const CAS = [
  { id: 1, refid: 'sign', descr: 'Signing CA', has_private_key: true },
  { id: 2, refid: 'keyless', descr: 'Keyless root', certificate_only: true, has_private_key: false },
  { id: 3, refid: 'revoked', descr: 'Revoked CA', has_private_key: true, revoked: true },
  { id: 4, refid: 'offline', descr: 'Offline root', has_private_key: true, offline: true },
  { id: 5, refid: 'pending', descr: 'Pending CA', pending: true },
]

function renderPicker(trustedCaId) {
  render(<SecuritySection settings={{}} updateSetting={vi.fn()} handleSave={vi.fn()} saving={false}
    hasPermission={() => true} encryptionStatus={null} setShowEnableEncryptionModal={vi.fn()}
    setShowDisableEncryptionModal={vi.fn()} anomalies={[]} anomaliesLoading={false} loadAnomalies={vi.fn()}
    mtlsSettings={{ enabled: true, trusted_ca_id: trustedCaId }} setMtlsSettings={vi.fn()}
    mtlsLoading={false} mtlsSaving={false} handleMtlsSave={vi.fn()} cas={CAS} />)
  // The mockup's native select; its empty first entry is the placeholder, not a CA
  const field = screen.getByLabelText('settings.mtls.trustedCA').closest('.field')
  return { field, labels: within(field).getAllByRole('option').filter((o) => o.value).map((o) => o.textContent) }
}

describe('SecuritySection mTLS trusted CA picker (#426)', () => {
  it('offers every CA usable as an anchor, keyless and offline included', () => {
    const { labels } = renderPicker(undefined)
    expect(labels).toEqual(['Signing CA', 'Keyless root', 'Offline root'])
  })

  it('keeps the saved CA listed even when it is revoked', () => {
    const { labels } = renderPicker('revoked')
    expect(labels).toEqual(['Signing CA', 'Keyless root', 'Revoked CA', 'Offline root'])
  })
})
