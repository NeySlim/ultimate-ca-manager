/**
 * The CA option short_lived_revocation (decision D3, #477): off, a certificate of 7 days or less
 * carries noRevAvail without CRL or OCSP pointer; on, the CA keeps both. Switched with write:cas.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'

const mocks = vi.hoisted(() => ({
  update: vi.fn(), showSuccess: vi.fn(), showError: vi.fn(), onChanged: vi.fn(),
}))

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key) => key, i18n: { language: 'en' } }),
  Trans: ({ children }) => children,
  initReactI18next: { type: '3rdParty', init: () => {} },
}))
vi.mock('../../contexts/NotificationContext', () => ({
  useNotification: () => ({ showSuccess: mocks.showSuccess, showError: mocks.showError }),
}))
vi.mock('../../services', () => ({ casService: { update: mocks.update } }))

import { ShortLivedRevocationField } from '../cas/ShortLivedRevocationField'

const off = { id: 1, descr: 'Issuing CA', short_lived_revocation: false }
const on = { ...off, short_lived_revocation: true }

beforeEach(() => vi.clearAllMocks())

describe('ShortLivedRevocationField', () => {
  it('reads off as no revocation for the short ones, with its help, and turns the exemption on', async () => {
    mocks.update.mockResolvedValue({ data: on })
    render(<ShortLivedRevocationField ca={off} canWrite onChanged={mocks.onChanged} />)
    expect(screen.getByText('cas.shortLivedRevocationOff')).toBeInTheDocument()
    expect(screen.getAllByText('cas.shortLivedRevocationHelp').length).toBeGreaterThan(0)
    fireEvent.click(screen.getByText('cas.keepShortLivedRevocation'))
    await waitFor(() => expect(mocks.update).toHaveBeenCalledWith(1, { shortLivedRevocation: true }))
    await waitFor(() => expect(mocks.onChanged).toHaveBeenCalledWith(on))
    expect(mocks.showSuccess).toHaveBeenCalledWith('cas.shortLivedRevocationChanged')
  })

  it('turns the exemption off', async () => {
    mocks.update.mockResolvedValue({ data: off })
    render(<ShortLivedRevocationField ca={on} canWrite onChanged={mocks.onChanged} />)
    expect(screen.getByText('cas.shortLivedRevocationOn')).toBeInTheDocument()
    fireEvent.click(screen.getByText('cas.dropShortLivedRevocation'))
    await waitFor(() => expect(mocks.update).toHaveBeenCalledWith(1, { shortLivedRevocation: false }))
  })

  it('reports a refusal', async () => {
    mocks.update.mockRejectedValue(new Error('shortLivedRevocation must be true or false'))
    render(<ShortLivedRevocationField ca={off} canWrite />)
    fireEvent.click(screen.getByText('cas.keepShortLivedRevocation'))
    await waitFor(() => expect(mocks.showError).toHaveBeenCalledWith('shortLivedRevocation must be true or false'))
  })

  it('offers no switch without write:cas', () => {
    render(<ShortLivedRevocationField ca={on} />)
    expect(screen.queryByText('cas.dropShortLivedRevocation')).toBeNull()
  })
})
