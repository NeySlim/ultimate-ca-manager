/** HSM details: why a provider cannot be used, as the API names it (`error_message`), refreshed by a failed test. */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import './pageRenderingSetup.jsx'

const { hsmService } = vi.hoisted(() => ({ hsmService: {} }))
vi.mock('../../services', async (original) => ({ ...(await original()), hsmService }))
vi.mock('../../components/ui/responsive', () => ({
  ResponsiveLayout: ({ children, slideOverContent }) => <div>{children}{slideOverContent}</div>,
  ResponsiveDataTable: ({ data, onRowClick }) => data.map(row => (
    <button key={row.id} type="button" onClick={() => onRowClick(row)}>{row.name}</button>
  )),
}))

import HSMPage from '../HSMPage'

const PROVIDER = { id: 1, name: 'Vault', provider_type: 'pkcs11', enabled: true, key_count: 0 }

describe('HSM details, a provider that cannot be used', () => {
  beforeEach(() => {
    hsmService.getStatus = vi.fn().mockResolvedValue({ data: {} })
    hsmService.getKeys = vi.fn().mockResolvedValue({ data: [] })
    hsmService.getProviders = vi.fn().mockResolvedValue({ data: [PROVIDER] })
  })

  it('shows the stored reason', async () => {
    hsmService.getProviders.mockResolvedValue({ data: [{ ...PROVIDER, error_message: 'PIN refused' }] })
    hsmService.getProvider = vi.fn().mockResolvedValue({ data: {} })
    render(<HSMPage />)
    fireEvent.click(await screen.findByText('Vault'))
    expect(await screen.findByText('hsm.connectionError')).toBeTruthy()
    expect(screen.getByText('PIN refused')).toBeTruthy()
  })

  it('shows the reason a test has just met', async () => {
    hsmService.getProvider = vi.fn().mockResolvedValue({ data: {} })
    hsmService.testProvider = vi.fn().mockResolvedValue({ data: { success: false, message: 'refused' } })
    render(<HSMPage />)
    fireEvent.click(await screen.findByText('Vault'))
    expect(screen.queryByText('hsm.connectionError')).toBeNull()
    hsmService.getProvider.mockResolvedValue({ data: { ...PROVIDER, enabled: false, error_message: 'PIN refused' } })
    fireEvent.click(screen.getByText('common.test'))
    expect(await screen.findByText('PIN refused')).toBeTruthy()
  })
})
