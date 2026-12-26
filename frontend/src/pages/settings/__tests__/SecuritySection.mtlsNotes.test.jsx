/**
 * The mTLS notes say what the server does: the listener reloads on its own, and Required
 * closes the HTTPS port to ACME, SCEP and EST clients and API keys without a certificate too.
 */
import { describe, it, expect, vi } from 'vitest'
import { cleanup, render, screen } from '@testing-library/react'
import en from '../../../i18n/locales/en.json'

const text = (key) => key.split('.').reduce((node, part) => node?.[part], en) ?? key
vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key) => key.split('.').reduce((node, part) => node?.[part], en) ?? key }),
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))
import SecuritySection from '../SecuritySection'
import { encryptionProp } from './encryptionProp'

function renderMtls(mtlsSettings, savedMtls) {
  render(<SecuritySection settings={{}} updateSetting={vi.fn()}
    hasPermission={() => true} encryption={encryptionProp()} anomalies={[]} anomaliesLoading={false} loadAnomalies={vi.fn()}
    mtlsSettings={mtlsSettings} savedMtls={savedMtls} setMtlsSettings={vi.fn()}
    mtlsLoading={false} cas={[]} />)
}

describe('SecuritySection mTLS notes', () => {
  it('no longer asks for a service restart', () => {
    renderMtls({ enabled: true })
    expect(screen.queryByText(/restart is required/i)).toBeNull()
    expect(screen.getByText(text('settings.mtls.reloadNote'))).toBeTruthy()
  })

  it('warns that Required refuses ACME, SCEP, EST and API keys without a certificate', () => {
    renderMtls({ enabled: true, required: true })
    const warning = screen.getByText(text('settings.mtls.requiredWarning'))
    for (const word of ['ACME', 'SCEP', 'EST', 'API key', 'TSA', 'CEP/CES', 'Kerberos', 'password', '/ssh/krl', '/ssh/setup']) {
      expect(warning.textContent).toContain(word)
    }
  })

  it('warns, when mTLS on is being turned off, that the certificate sessions end', () => {
    renderMtls({ enabled: false }, { enabled: true })
    const warning = screen.getByText(text('settings.mtls.offWarning'))
    expect(warning.textContent).toMatch(/signs out every session a client certificate opened or unlocked, yours included/)
  })

  it('says that mTLS on without a CA signs no one in, a checking proxy apart', () => {
    const note = () => screen.queryByText(text('settings.mtls.noCa'))
    renderMtls({ enabled: true, trusted_ca_id: '' })
    expect(note()).toHaveTextContent(/no client certificate.*proxy/i)
    cleanup()
    renderMtls({ enabled: true, trusted_ca_id: 'ca-1' })
    expect(note()).toBeNull()
    cleanup()
    renderMtls({ enabled: false, trusted_ca_id: '' })
    expect(note()).toBeNull()
  })

  it('says nothing of it while mTLS stays off', () => {
    renderMtls({ enabled: false }, { enabled: false })
    expect(screen.queryByText(text('settings.mtls.offWarning'))).toBeNull()
  })
})
