/**
 * CreateCAModal and the CA/Browser Forum mode (#483): a root asks for it, a TLS subordinate of a CA
 * in it inherits it, and a refusal of the mode lists its violations in the form.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'

const mocks = vi.hoisted(() => ({ create: vi.fn(), getProviders: vi.fn(), showSuccess: vi.fn(), showError: vi.fn() }))

vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (key, p) => (p ? `${key} ${JSON.stringify(p)}` : key) }) }))
vi.mock('../../../services', () => ({
  casService: { create: mocks.create },
  hsmService: { getProviders: mocks.getProviders, getSigningKeys: vi.fn() },
}))
vi.mock('../../../contexts', () => ({ useNotification: () => ({ showSuccess: mocks.showSuccess, showError: mocks.showError }) }))
vi.mock('../../../hooks', () => ({ useWebSocket: () => ({ muteToasts: vi.fn() }) }))
vi.mock('../../../lib/utils', () => ({
  extractData: (r) => r?.data ?? r, cn: (...a) => a.filter(Boolean).join(' '), downloadBlob: vi.fn(),
}))

import { CreateCAModal } from '../CreateCAModal'

const CAS = [
  { id: 7, name: 'Public Root', has_private_key: true, cabf_mode: true },
  { id: 8, name: 'Lab Root', has_private_key: true, cabf_mode: false },
]

function open() {
  mocks.getProviders.mockResolvedValue({ data: [] })
  mocks.create.mockResolvedValue({ data: { id: 1 } })
  render(<CreateCAModal open onClose={vi.fn()} cas={CAS} onSuccess={vi.fn()} />)
  fireEvent.change(screen.getByLabelText('common.commonName (CN)'), { target: { value: 'New CA' } })
}

const sent = () => mocks.create.mock.calls[0][0]

describe('CreateCAModal CA/Browser Forum mode', () => {
  beforeEach(() => vi.clearAllMocks())

  it('sends nothing about the mode for a root left out of it', async () => {
    open()
    fireEvent.click(screen.getByText('common.createCA'))
    await waitFor(() => expect(mocks.create).toHaveBeenCalled())
    expect(sent()).not.toHaveProperty('cabfMode')
    expect(screen.queryByLabelText('cas.cabf.validationType')).toBeNull()
  })

  it('creates a root in the mode with its validation type', async () => {
    open()
    fireEvent.click(screen.getByLabelText(/cas.cabf.createRoot/))
    fireEvent.change(screen.getByLabelText('cas.cabf.validationType'), { target: { value: 'ev' } })
    fireEvent.click(screen.getByText('common.createCA'))
    await waitFor(() => expect(mocks.create).toHaveBeenCalled())
    expect(sent()).toMatchObject({ cabfMode: true, cabfValidationType: 'ev' })
  })

  it('names the mode a TLS subordinate inherits, and none under a parent out of it', async () => {
    open()
    fireEvent.change(screen.getByLabelText('common.type'), { target: { value: 'intermediate' } })
    expect(screen.queryByLabelText(/cas.cabf.createRoot/)).toBeNull()
    fireEvent.change(screen.getByLabelText('cas.parentCA'), { target: { value: '7' } })
    expect(screen.getByTestId('cabf-inherited').textContent).toContain('Public Root')
    fireEvent.change(screen.getByLabelText('cas.parentCA'), { target: { value: '8' } })
    expect(screen.queryByTestId('cabf-inherited')).toBeNull()
  })

  it.each([['7', ['serverAuth']], ['8', []]])('sends the EKU the parent %s accepts by default', async (parent, eku) => {
    open()
    fireEvent.change(screen.getByLabelText('common.type'), { target: { value: 'intermediate' } })
    fireEvent.change(screen.getByLabelText('cas.parentCA'), { target: { value: parent } })
    fireEvent.click(screen.getByText('common.createCA'))
    await waitFor(() => expect(mocks.create).toHaveBeenCalled())
    // Under a parent in the mode a TLS subordinate carries serverAuth (BR 7.1.2.6); elsewhere none is asked
    expect(sent().extendedKeyUsage).toEqual(eku)
  })

  it('lists the violations of a refusal of the mode in the form', async () => {
    open()
    mocks.create.mockRejectedValue(Object.assign(new Error('Refused by the CA/Browser Forum mode'), {
      status: 400, data: { type: 'urn:ucm:problem:cabf-refused', details: { br_version: '2.3.2', violations: [
        { section: '4.9.7', code: 'cabf.protocol_base_url_missing', message: 'no protocol base URL is configured' },
      ] } },
    }))
    fireEvent.click(screen.getByLabelText(/cas.cabf.createRoot/))
    fireEvent.click(screen.getByText('common.createCA'))
    const refusal = await screen.findByTestId('cabf-refusal')
    expect(refusal.textContent).toContain('BR 4.9.7')
    // The code worded in the interface's language (this mock returns the key), not the server's English
    expect(refusal.textContent).toContain('cabf.codes.protocol_base_url_missing')
    expect(refusal.textContent).not.toContain('no protocol base URL is configured')
    expect(refusal.textContent).toContain('cabf.protocol_base_url_missing')
    expect(mocks.showError).not.toHaveBeenCalled()
  })
})
