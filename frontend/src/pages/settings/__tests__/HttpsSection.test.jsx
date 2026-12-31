import { describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key) => key }),
}))

vi.mock('../../../components', () => ({
  Button: ({ children, ...props }) => <button {...props}>{children}</button>,
  Badge: ({ children }) => <span>{children}</span>,
}))

import HttpsSection from '../HttpsSection'
import { blockedWhileSuspended } from '../../../components/shell/__tests__/writeGuardProbe'

const renderSection = (httpsInfo, onUnbindHttpsCert = vi.fn()) => {
  render(
    <HttpsSection
      httpsInfo={httpsInfo}
      selectedHttpsCert={null}
      setSelectedHttpsCert={vi.fn()}
      setShowCertPicker={vi.fn()}
      handleApplyUcmCert={vi.fn()}
      handleRegenerateHttpsCert={vi.fn()}
      setShowHttpsImportModal={vi.fn()}
      onUnbindHttpsCert={onUnbindHttpsCert}
    />
  )
  return onUnbindHttpsCert
}

describe('HttpsSection bound certificate indicator (#303 follow-up)', () => {
  it('shows the bound certificate and triggers unbind', () => {
    const onUnbind = renderSection({
      type: 'CA-Signed',
      bound_certificate: { refid: 'ref-1', descr: 'Web UI cert', exists: true },
    })
    expect(screen.getByText(/settings\.httpsBoundwork\.sepWeb UI cert/)).toBeInTheDocument()
    expect(screen.getByText('settings.httpsBoundDesc')).toBeInTheDocument()
    fireEvent.click(screen.getByText('settings.httpsUnbind'))
    expect(onUnbind).toHaveBeenCalled()
  })

  it('names the bound certificate by its CN with the description alongside (#365)', () => {
    renderSection({
      type: 'CA-Signed',
      bound_certificate: { refid: 'ref-1', common_name: 'ucm.example.com', descr: 'Web UI cert', exists: true },
    })
    expect(screen.getByText('settings.httpsBoundwork.sepucm.example.com · Web UI cert')).toBeInTheDocument()
  })

  it('makes the unbound state explicit', () => {
    renderSection({ type: 'Self-Signed' })
    expect(screen.getByText('settings.httpsNotBound')).toBeInTheDocument()
    expect(screen.queryByText('settings.httpsUnbind')).not.toBeInTheDocument()
  })

  it('says when a renewal left the binding on the previous certificate', () => {
    renderSection({
      type: 'CA-Signed',
      bound_certificate: { refid: 'ref-1', descr: 'Web UI cert', exists: true, needs_attention: {
        reason: 'successor_without_key', successor_id: 9, successor_refid: 'ref-2',
        successor_descr: 'Web UI cert', successor_has_key: false } },
    })
    expect(screen.getByText('settings.httpsLeftBehind')).toBeInTheDocument()
    expect(screen.getByText('settings.httpsLeftBehindNoKey')).toBeInTheDocument()
    expect(screen.queryByText('settings.httpsSelectRenewed')).not.toBeInTheDocument()
  })

  it('offers the renewed certificate once UCM holds its key', () => {
    const select = vi.fn()
    render(
      <HttpsSection
        httpsInfo={{ type: 'CA-Signed', bound_certificate: { refid: 'ref-1', exists: true, needs_attention: {
          reason: 'successor_without_key', successor_id: 9, successor_refid: 'ref-2',
          successor_descr: 'Web UI cert', successor_has_key: true } } }}
        selectedHttpsCert={null} setSelectedHttpsCert={select} setShowCertPicker={vi.fn()}
        handleApplyUcmCert={vi.fn()} handleRegenerateHttpsCert={vi.fn()}
        setShowHttpsImportModal={vi.fn()} onUnbindHttpsCert={vi.fn()}
      />
    )
    fireEvent.click(screen.getByText('settings.httpsSelectRenewed'))
    expect(select).toHaveBeenCalledWith(expect.objectContaining({ id: 9 }))
  })

  it('says the renewed certificate was superseded and offers no selection', () => {
    renderSection({
      type: 'CA-Signed',
      bound_certificate: { refid: 'ref-1', exists: true, needs_attention: {
        reason: 'successor_without_key', successor_id: 9, successor_refid: 'ref-2',
        successor_descr: 'Web UI cert', successor_has_key: true, successor_archived: true } },
    })
    expect(screen.getByText('settings.httpsLeftBehindSuperseded')).toBeInTheDocument()
    expect(screen.queryByText('settings.httpsSelectRenewed')).not.toBeInTheDocument()
  })
})

describe('HttpsSection served certificate (#452)', () => {
  const recorded = 'AA:BB'
  it('says a certificate written but not served yet, with the one the listener presents', () => {
    renderSection({ type: 'CA-Signed', fingerprint: recorded, served: { fingerprint: 'CC:DD', matches: false } })
    expect(screen.getByText('settings.httpsNotServedYet')).toBeInTheDocument()
    expect(screen.getByText('settings.httpsNotServedYetDesc')).toBeInTheDocument()
    expect(screen.getByText('settings.httpsServedFingerprint')).toBeInTheDocument()
    expect(screen.getByText('CC:DD')).toBeInTheDocument()
  })

  it('says nothing more while the recorded certificate is the one served', () => {
    renderSection({ type: 'CA-Signed', fingerprint: recorded, served: { fingerprint: recorded, matches: true } })
    expect(screen.queryByText('settings.httpsNotServedYet')).not.toBeInTheDocument()
    expect(screen.queryByText('settings.httpsServedFingerprint')).not.toBeInTheDocument()
  })

  it('says nothing when the served certificate is not known here', () => {
    renderSection({ type: 'CA-Signed', fingerprint: recorded, served: { fingerprint: null, matches: null } })
    expect(screen.queryByText('settings.httpsNotServedYet')).not.toBeInTheDocument()
  })
})

describe('HttpsSection write guard', () => {
  it('suspends Import a certificate with the other writes', () => {
    renderSection({ common_name: 'ucm.example.com', issuer: 'UCM', valid_to: '2027-01-01T00:00:00Z', fingerprint: 'AA', type: 'self_signed' })
    expect(blockedWhileSuspended(screen.getByText('common.importCertificate').closest('button'))).toBe(true)
  })
})

describe('HttpsSection: the chosen certificate against the names this interface is reached by', () => {
  const draw = (httpsNameCheck) => render(
    <HttpsSection httpsInfo={{}} selectedHttpsCert={{ id: 7, common_name: 'a.example' }} httpsNameCheck={httpsNameCheck}
      setSelectedHttpsCert={vi.fn()} setShowCertPicker={vi.fn()} handleApplyUcmCert={vi.fn()}
      handleRegenerateHttpsCert={vi.fn()} setShowHttpsImportModal={vi.fn()} />,
  )
  const references = [{ host: 'b.example', source: 'request', covered: false }, { host: 'a.example', source: 'base_url', covered: true }]

  it('warns under the selector when a host is not covered', () => {
    draw({ names: ['a.example'], covered: false, references, hsts: true, skipped: null })
    expect(document.getElementById('https-name-mismatch')).toHaveTextContent('settings.httpsNameNotCovered')
  })

  it('says a certificate without a SAN is refused for every address', () => {
    draw({ names: [], covered: false, references, hsts: false, skipped: null })
    expect(document.getElementById('https-name-mismatch')).toHaveTextContent('settings.httpsNameMismatchNoSan')
  })

  it('says nothing when covered, behind a proxy, or not answered', () => {
    for (const check of [{ names: ['a.example'], covered: true, references: [] }, { names: [], covered: null, skipped: 'behind_proxy' }, null]) {
      const { unmount } = draw(check)
      expect(document.getElementById('https-name-mismatch')).toBeNull()
      unmount()
    }
  })
})

describe('HttpsSection, chain of the certificate chosen', () => {
  const choose = (chain_gap, name = {}) => render(
    <HttpsSection httpsInfo={{}} selectedHttpsCert={{ id: 7, common_name: 'ucm.example.com' }} httpsNameCheck={{ covered: true, references: [], ...name, chain_gap }}
      setSelectedHttpsCert={vi.fn()} setShowCertPicker={vi.fn()} handleApplyUcmCert={vi.fn()} handleRegenerateHttpsCert={vi.fn()} setShowHttpsImportModal={vi.fn()} />)
  const notice = () => document.querySelector('#https-chain-gap')

  it.each([['direct', true], ['upper', false]])('says before applying which CA is missing (%s)', (position, warned) => {
    choose({ position, missing_issuer: 'CN=Example CA,O=Example' })
    expect(notice()).toHaveTextContent(`export.chainGap.${position}`)
    expect(notice().classList.contains('warn')).toBe(warned)
    expect(screen.getByTitle('CN=Example CA,O=Example')).toBeInTheDocument()
  })

  it('says nothing when the chain is complete', () => {
    choose(null)
    expect(notice()).toBeNull()
  })

  it('says it behind a proxy too, where the names are not checked', () => {
    choose({ position: 'direct', missing_issuer: 'CN=Example CA' }, { skipped: 'behind_proxy', covered: null })
    expect(notice()).not.toBeNull()
  })
})
