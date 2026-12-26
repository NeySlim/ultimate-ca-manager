/**
 * A trusted CA saved with mTLS off holds the CA's deletion, so the field stays
 * reachable to clear it (#522).
 */
import { describe, it, expect, vi } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'
import en from '../../../i18n/locales/en.json'

const text = (key) => key.split('.').reduce((node, part) => node?.[part], en) ?? key
vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key) => key.split('.').reduce((node, part) => node?.[part], en) ?? key }),
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))
import SecuritySection from '../SecuritySection'

const CAS = [{ id: 1, refid: 'ca-1', descr: 'Saved Root' }, { id: 2, refid: 'ca-2', descr: 'Other Root' }]

function renderMtls(mtlsSettings, savedMtls, cas = CAS) {
  const setMtlsSettings = vi.fn()
  render(<SecuritySection settings={{}} updateSetting={vi.fn()} handleSave={vi.fn()} saving={false}
    hasPermission={() => true} encryptionStatus={null} setShowEnableEncryptionModal={vi.fn()}
    setShowDisableEncryptionModal={vi.fn()} anomalies={[]} anomaliesLoading={false} loadAnomalies={vi.fn()}
    mtlsSettings={mtlsSettings} savedMtls={savedMtls} setMtlsSettings={setMtlsSettings}
    mtlsLoading={false} mtlsSaving={false} handleMtlsSave={vi.fn()} cas={cas} />)
  return setMtlsSettings
}

const field = () => screen.queryByLabelText(text('settings.mtls.trustedCA'))
const options = () => [...field().options].map((o) => ({ value: o.value, disabled: o.disabled }))

describe('SecuritySection mTLS trusted CA', () => {
  it('stays on screen with mTLS off while a CA is saved, with None to choose', () => {
    const set = renderMtls({ enabled: false, trusted_ca_id: 'ca-1' }, { enabled: false, trusted_ca_id: 'ca-1' })
    expect(field().value).toBe('ca-1')
    expect(options()[0]).toEqual({ value: '', disabled: false })
    expect(field().options[0].textContent).toBe(text('common.none'))

    fireEvent.change(field(), { target: { value: '' } })
    expect(set.mock.calls[0][0]({ enabled: false, trusted_ca_id: 'ca-1' })).toEqual({ enabled: false, trusted_ca_id: '' })
  })

  it('does not vanish once None is picked and not yet saved', () => {
    renderMtls({ enabled: false, trusted_ca_id: '' }, { enabled: false, trusted_ca_id: 'ca-1' })
    expect(field().value).toBe('')
  })

  it('is not shown with mTLS off and no CA saved', () => {
    renderMtls({ enabled: false, trusted_ca_id: null }, { enabled: false, trusted_ca_id: null })
    expect(field()).toBeNull()
  })

  it('keeps the saved CA listed after None, even one the picker would leave out', () => {
    const revoked = [{ id: 1, refid: 'ca-1', descr: 'Revoked Root', revoked: true }]
    renderMtls({ enabled: false, trusted_ca_id: '' }, { enabled: false, trusted_ca_id: 'ca-1' }, revoked)
    expect(options().map((o) => o.value)).toContain('ca-1')
  })

  it('stays on screen for a CA picked and then mTLS turned off before saving', () => {
    renderMtls({ enabled: false, trusted_ca_id: 'ca-2' }, { enabled: false, trusted_ca_id: null })
    expect(field().value).toBe('ca-2')
    expect(options()[0].value).toBe('')
  })

  it('keeps a saved CA as an option, under its name, when the CA list did not load', () => {
    const saved = { enabled: false, trusted_ca_id: 'ca-1', trusted_ca: { refid: 'ca-1', name: 'Saved Root' } }
    renderMtls(saved, saved, [])
    expect(field().value).toBe('ca-1')
    expect([...field().options].map((o) => o.textContent)).toEqual([text('common.none'), 'Saved Root'])
  })

  it('names an unlisted CA by its refid when the name held is of another', () => {
    renderMtls({ enabled: false, trusted_ca_id: 'ca-2' },
      { enabled: false, trusted_ca_id: 'ca-2', trusted_ca: { refid: 'ca-1', name: 'Saved Root' } }, [])
    expect([...field().options].map((o) => o.textContent)).toEqual([text('common.none'), 'ca-2'])
  })

  // mTLS may be on without a CA (a proxy that verifies the certificates)
  it('offers None with mTLS on too', () => {
    renderMtls({ enabled: true, trusted_ca_id: 'ca-1' }, { enabled: true, trusted_ca_id: 'ca-1' })
    expect(options()[0]).toEqual({ value: '', disabled: false })
    expect(field().options[0].textContent).toBe(text('common.none'))
  })
})
