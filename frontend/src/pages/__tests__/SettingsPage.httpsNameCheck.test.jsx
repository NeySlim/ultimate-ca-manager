/**
 * Settings › HTTPS: a certificate that does not cover the names this interface is reached
 * by takes a second confirmation, in danger tone, naming those hosts; nothing is posted
 * without « Apply anyway ». The apply offered after an import goes the same way.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

vi.mock('../settings/HttpsSection', () => ({
  default: ({ setSelectedHttpsCert, handleApplyUcmCert, httpsNameCheck }) => (
    <>
      <button type="button" onClick={() => setSelectedHttpsCert({ id: 7, common_name: 'a.example' })}>pick</button>
      <button type="button" onClick={handleApplyUcmCert}>apply</button>
      <p data-testid="check">{httpsNameCheck ? String(httpsNameCheck.covered) : 'none'}</p>
    </>
  ),
}))
vi.mock('../../components/SmartImport', () => ({
  SmartImportModal: ({ onImportComplete }) => (
    <button type="button" onClick={() => onImportComplete({ id: 9, has_private_key: true })}>imported</button>
  ),
}))
vi.mock('../../hooks/usePermission', () => ({
  usePermission: () => ({
    hasPermission: () => true, canRead: () => true, canWrite: () => true, canDelete: () => true,
    isAdmin: () => true, permissions: ['*'],
  }),
}))

import { notificationSpies } from './pageRenderingSetup.jsx'
import SettingsPage from '../SettingsPage'
import { systemService } from '../../services/system.service'
import { dropAllDrafts } from '../../lib/draftMemory'

const MISMATCH = {
  names: ['a.example'], covered: false, hsts: true, skipped: null,
  references: [{ host: 'b.example', source: 'request', covered: false }],
}

beforeEach(() => {
  systemService.getHttpsCertInfo = vi.fn().mockResolvedValue({ data: {} })
  systemService.applyHttpsCert = vi.fn().mockResolvedValue({ data: { listener_reload: 'reloading' } })
  systemService.getHttpsNameCheck = vi.fn().mockResolvedValue({ data: MISMATCH })
  window.history.replaceState(null, '', '/settings')
})
afterEach(() => { vi.clearAllMocks(); dropAllDrafts() })

async function onHttps() {
  render(<MemoryRouter initialEntries={['/settings?tab=https']}><SettingsPage /></MemoryRouter>)
  await screen.findByText('pick', {}, { timeout: 5000 })
}

// The apply confirmation answered yes, the name one answered `second`
const answers = (second) => {
  notificationSpies.showConfirm = vi.fn().mockResolvedValueOnce(true).mockResolvedValueOnce(second)
}

describe('SettingsPage: HTTPS name check', { timeout: 20000 }, () => {
  it('reads the check once a certificate is chosen', async () => {
    answers(false)
    await onHttps()
    await act(async () => { screen.getByText('pick').click() })
    await waitFor(() => expect(screen.getByTestId('check')).toHaveTextContent('false'))
    expect(systemService.getHttpsNameCheck).toHaveBeenCalledWith(7)
  })

  it('posts nothing without « Apply anyway »', async () => {
    answers(false)
    await onHttps()
    await act(async () => { screen.getByText('pick').click() })
    await act(async () => { screen.getByText('apply').click() })
    await waitFor(() => expect(notificationSpies.showConfirm).toHaveBeenCalledTimes(2))
    const [message, options] = notificationSpies.showConfirm.mock.calls[1]
    expect(message).toContain('settings.httpsNameMismatchBody')
    expect(message).toContain('settings.httpsNameMismatchHsts')
    expect(options).toMatchObject({ variant: 'danger', confirmText: 'settings.httpsNameMismatchApply', title: 'settings.httpsNameMismatchTitle' })
    expect(systemService.applyHttpsCert).not.toHaveBeenCalled()
  })

  it('applies once « Apply anyway » is chosen', async () => {
    answers(true)
    await onHttps()
    await act(async () => { screen.getByText('pick').click() })
    await act(async () => { screen.getByText('apply').click() })
    await waitFor(() => expect(systemService.applyHttpsCert).toHaveBeenCalledWith({ cert_id: 7 }))
  })

  it('asks nothing more for a covered certificate', async () => {
    notificationSpies.showConfirm = vi.fn().mockResolvedValue(true)
    systemService.getHttpsNameCheck = vi.fn().mockResolvedValue({ data: { ...MISMATCH, covered: true, references: [] } })
    await onHttps()
    await act(async () => { screen.getByText('pick').click() })
    await act(async () => { screen.getByText('apply').click() })
    await waitFor(() => expect(systemService.applyHttpsCert).toHaveBeenCalled())
    expect(notificationSpies.showConfirm).toHaveBeenCalledTimes(1)
  })

  it('the apply after an import checks the names the same way', async () => {
    answers(false)
    await onHttps()
    await act(async () => { screen.getByText('imported').click() })
    await waitFor(() => expect(notificationSpies.showConfirm).toHaveBeenCalledTimes(2))
    expect(systemService.getHttpsNameCheck).toHaveBeenCalledWith(9)
    expect(notificationSpies.showConfirm.mock.calls[1][1]).toMatchObject({ variant: 'danger' })
    expect(systemService.applyHttpsCert).not.toHaveBeenCalled()
  })
})

describe('SettingsPage: chain of the HTTPS certificate', { timeout: 20000 }, () => {
  const GAP = { position: 'direct', missing_issuer: 'CN=Example CA' }
  const COVERED = { ...MISMATCH, covered: true, references: [] }
  const checked = (data) => { systemService.getHttpsNameCheck = data ? vi.fn().mockResolvedValue({ data }) : vi.fn().mockRejectedValue(new Error('500')) }
  const applied = (chain_gap) => { systemService.applyHttpsCert = vi.fn().mockResolvedValue({ data: { listener_reload: 'reloading', chain_gap } }) }
  beforeEach(() => { notificationSpies.showConfirm = vi.fn().mockResolvedValue(true) })

  it('names the missing CA in the confirmation that follows an import', async () => {
    checked({ ...COVERED, chain_gap: GAP }); applied(GAP)
    await onHttps()
    await act(async () => { screen.getByText('imported').click() })
    await waitFor(() => expect(systemService.applyHttpsCert).toHaveBeenCalled())
    expect(notificationSpies.showConfirm.mock.calls[0][0]).toContain('export.chainGap.direct')
    expect(notificationSpies.showWarning).not.toHaveBeenCalled()
  })

  it.each(['apply', 'imported'])('says it after the apply when the check gave no answer (%s)', async (way) => {
    checked(null); applied(GAP)
    await onHttps()
    if (way === 'apply') await act(async () => { screen.getByText('pick').click() })
    await act(async () => { screen.getByText(way).click() })
    await waitFor(() => expect(notificationSpies.showWarning).toHaveBeenCalledWith(expect.stringContaining('export.chainGap.direct')))
  })

  it.each(['apply', 'imported'])('says nothing for a complete chain (%s)', async (way) => {
    checked({ ...COVERED, chain_gap: null }); applied(null)
    await onHttps()
    if (way === 'apply') await act(async () => { screen.getByText('pick').click() })
    await act(async () => { screen.getByText(way).click() })
    await waitFor(() => expect(systemService.applyHttpsCert).toHaveBeenCalled())
    expect(notificationSpies.showConfirm.mock.calls[0][0]).not.toContain('chainGap')
    expect(notificationSpies.showWarning).not.toHaveBeenCalled()
  })

  it.each(['apply', 'imported'])('names the CAs served without, whatever the check said (%s)', async (way) => {
    checked({ ...COVERED, chain_gap: null })
    systemService.applyHttpsCert = vi.fn().mockResolvedValue({ data: { listener_reload: 'reloading', chain_gap: null, chain_left_out: ['CN=Old Root,O=Example'] } })
    await onHttps()
    if (way === 'apply') await act(async () => { screen.getByText('pick').click() })
    await act(async () => { screen.getByText(way).click() })
    await waitFor(() => expect(notificationSpies.showWarning).toHaveBeenCalledWith(expect.stringContaining('settings.httpsChainLeftOut')))
  })

  it('does not say it twice when the page showed it before', async () => {
    checked({ ...COVERED, chain_gap: GAP }); applied(GAP)
    await onHttps()
    await act(async () => { screen.getByText('pick').click() })
    await act(async () => { screen.getByText('apply').click() })
    await waitFor(() => expect(notificationSpies.showSuccess).toHaveBeenCalled())
    expect(notificationSpies.showWarning).not.toHaveBeenCalled()
  })
})
