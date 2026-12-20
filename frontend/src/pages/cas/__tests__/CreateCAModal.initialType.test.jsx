/**
 * CreateCAModal opened from the PKI setup assistant: `initialType` and `initialParentId` choose the
 * type and the parent at the opening, as `initialData` does; without them the form opens on a root.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'

const mocks = vi.hoisted(() => ({ create: vi.fn(), getProviders: vi.fn() }))

vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (key) => key }) }))
vi.mock('../../../services', () => ({
  casService: { create: mocks.create },
  hsmService: { getProviders: mocks.getProviders, getSigningKeys: vi.fn() },
}))
vi.mock('../../../contexts', () => ({ useNotification: () => ({ showSuccess: vi.fn(), showError: vi.fn() }) }))
vi.mock('../../../hooks', () => ({ useWebSocket: () => ({ muteToasts: vi.fn() }) }))

import { CreateCAModal } from '../CreateCAModal'

const CAS = [
  { id: 7, name: 'Other root', is_root: true, has_private_key: true },
  { id: 9, name: 'Chosen root', is_root: true, has_private_key: true },
]

describe('CreateCAModal initial type and parent', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mocks.getProviders.mockResolvedValue({ data: [] })
    mocks.create.mockResolvedValue({ data: { id: 1 } })
  })

  it('opens as an intermediate under the parent it is given, and sends that parent', async () => {
    render(<CreateCAModal open onClose={vi.fn()} cas={CAS} onSuccess={vi.fn()} initialType="intermediate" initialParentId={9} />)
    expect(screen.getByLabelText('common.type')).toHaveValue('intermediate')
    expect(screen.getByLabelText('cas.parentCA')).toHaveValue('9')
    fireEvent.change(screen.getByLabelText('common.commonName (CN)'), { target: { value: 'Issuing' } })
    fireEvent.click(screen.getByText('common.createCA'))
    await waitFor(() => expect(mocks.create).toHaveBeenCalled())
    expect(mocks.create.mock.calls[0][0]).toMatchObject({ type: 'intermediate', parentCAId: '9' })
  })

  it('opens as a root when asked for one', () => {
    render(<CreateCAModal open onClose={vi.fn()} cas={CAS} onSuccess={vi.fn()} initialType="root" />)
    expect(screen.getByLabelText('common.type')).toHaveValue('root')
    expect(screen.queryByLabelText('cas.parentCA')).toBeNull()
  })

  it('opens as a root without the props, as before', () => {
    render(<CreateCAModal open onClose={vi.fn()} cas={CAS} onSuccess={vi.fn()} />)
    expect(screen.getByLabelText('common.type')).toHaveValue('root')
  })
})
