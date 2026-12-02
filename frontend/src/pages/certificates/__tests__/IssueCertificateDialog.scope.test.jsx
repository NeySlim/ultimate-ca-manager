/**
 * An account holding write:certificates on some CAs only (#464): the issue form asks the server for
 * the CAs it may issue from, and offers only those of its scope, whatever list it was given.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { LABEL } from './issueFormTestUtils'
import { apiContract } from '../../../test/apiContract'

const mocks = vi.hoisted(() => ({ casGetAll: vi.fn(), auth: {} }))
vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (key) => key }) }))
vi.mock('../../../contexts', () => ({ useNotification: () => ({ showSuccess: vi.fn(), showWarning: vi.fn(), showError: vi.fn(), showConfirm: vi.fn() }) }))
vi.mock('../../../contexts/AuthContext', () => ({ useAuth: () => mocks.auth }))
vi.mock('../../../services', () => ({
  certificatesService: { create: vi.fn(), renew: vi.fn() },
  csrsService: { upload: vi.fn(), sign: vi.fn(), previewSans: vi.fn() },
  casService: { getAll: (...a) => mocks.casGetAll(...a) },
  templatesService: { getAll: vi.fn().mockResolvedValue({ data: [] }), getForCA: vi.fn().mockResolvedValue({ data: [] }) },
  ekuService: { getKnown: vi.fn().mockResolvedValue({ data: { ekus: [] } }) },
  policiesService: { getEffective: vi.fn().mockResolvedValue({ data: { allowed_key_types: null } }) },
  toolsService: { decodeCsr: vi.fn() },
}))

import { IssueCertificateDialog } from '../IssueCertificateDialog'

const SESSION = apiContract('auth_verify_scoped')
// CA 3 is in the write:certificates scope, CA 5 in the read one only, CA 9 in none
const ALL_CAS = [3, 5, 9].map((id) => ({ id, refid: `r${id}`, descr: `CA ${id}`, has_private_key: true }))

const optionsOfCa = () => within(screen.getByLabelText(LABEL.ca)).getAllByRole('option').map((o) => o.value).filter(Boolean)

beforeEach(() => {
  vi.clearAllMocks()
  // A server that would not filter: the form still offers the scope's CAs only
  mocks.casGetAll.mockResolvedValue({ data: ALL_CAS })
})

describe('the issue form of an account limited to some CAs', () => {
  it('offers the CAs where the account may issue, read for that permission', async () => {
    mocks.auth = { permissions: SESSION.permissions, caScopes: SESSION.ca_scopes }
    render(<MemoryRouter><IssueCertificateDialog open onOpenChange={vi.fn()} cas={ALL_CAS} /></MemoryRouter>)
    await waitFor(() => expect(mocks.casGetAll).toHaveBeenCalledWith({ for: 'write:certificates' }))
    await waitFor(() => expect(optionsOfCa()).toEqual(['3']))
  })

  it('an account issuing on every CA keeps the list it was given', async () => {
    mocks.auth = { permissions: ['read:cas', 'read:certificates', 'write:certificates'], caScopes: {} }
    render(<MemoryRouter><IssueCertificateDialog open onOpenChange={vi.fn()} cas={ALL_CAS} /></MemoryRouter>)
    await waitFor(() => expect(optionsOfCa()).toEqual(['3', '5', '9']))
    expect(mocks.casGetAll).not.toHaveBeenCalled()
  })

  it('an account issuing on every CA without read:cas asks for the CAs it may issue from', async () => {
    mocks.auth = { permissions: ['read:certificates', 'write:certificates'], caScopes: {} }
    render(<MemoryRouter><IssueCertificateDialog open onOpenChange={vi.fn()} cas={[]} /></MemoryRouter>)
    await waitFor(() => expect(mocks.casGetAll).toHaveBeenCalledWith({ for: 'write:certificates' }))
    await waitFor(() => expect(optionsOfCa()).toEqual(['3', '5', '9']))
  })

  it('a CA list the server refuses offers no CA and no error', async () => {
    mocks.auth = { permissions: SESSION.permissions, caScopes: SESSION.ca_scopes }
    mocks.casGetAll.mockRejectedValue(new Error('Forbidden'))
    render(<MemoryRouter><IssueCertificateDialog open onOpenChange={vi.fn()} cas={ALL_CAS} /></MemoryRouter>)
    await waitFor(() => expect(mocks.casGetAll).toHaveBeenCalled())
    expect(optionsOfCa()).toEqual([])
  })

  it('offers the CSR path on write:csrs held on some CAs', async () => {
    mocks.auth = { permissions: SESSION.permissions, caScopes: { ...SESSION.ca_scopes, 'write:csrs': [3] } }
    const { container } = render(<MemoryRouter><IssueCertificateDialog open onOpenChange={vi.fn()} cas={ALL_CAS} /></MemoryRouter>)
    await waitFor(() => expect(optionsOfCa()).toEqual(['3']))
    expect(container.ownerDocument.querySelector('input[type=radio][value="csr"]')).not.toBeNull()
  })
})
