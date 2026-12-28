/**
 * An intermediate CA or a cross-certificate an approval policy holds: the dialog says it waits, with the way
 * to the request, and nothing is told created.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, useLocation } from 'react-router'

const mocks = vi.hoisted(() => ({ create: vi.fn(), crossSign: vi.fn(), getAll: vi.fn(), success: vi.fn(), reads: true }))
vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key, vars) => (vars?.policy ? `${key} ${vars.name} ${vars.policy}` : key), i18n: { language: 'en' } }),
}))
vi.mock('../../../services', () => ({
  casService: { create: mocks.create, crossSign: mocks.crossSign, getAll: mocks.getAll, getCrossCertificates: async () => ({ data: [] }) },
  hsmService: { getProviders: async () => ({ data: [] }), getSigningKeys: vi.fn() },
}))
vi.mock('../../../contexts', () => ({ useNotification: () => ({ showSuccess: mocks.success, showError: vi.fn(), showWarning: vi.fn(), showConfirm: vi.fn() }) }))
vi.mock('../../../hooks', () => ({
  useWebSocket: () => ({ muteToasts: vi.fn() }), usePermission: () => ({ canAny: () => mocks.reads, hasPermission: () => true }),
}))

import { CreateCAModal } from '../../../pages/cas/CreateCAModal'
import { CrossCertificatesSection } from '../../cas/CrossCertificatesSection'

const HELD = { data: { approval_required: true, approval_id: 41, policy_name: 'Two pairs of eyes', status: 'pending_approval' } }
const Where = () => { const at = useLocation(); return <p data-testid="where">{at.pathname + at.search}</p> }
const mount = (ui) => render(<MemoryRouter>{ui}<Where /></MemoryRouter>)
beforeEach(() => { vi.clearAllMocks(); mocks.reads = true })

const createHeld = async (props = {}) => {
  mocks.create.mockResolvedValue(HELD)
  const handlers = { onClose: vi.fn(), onSuccess: vi.fn(), ...props }
  mount(<CreateCAModal open cas={[]} {...handlers} />)
  fireEvent.change(screen.getByLabelText('common.commonName (CN)'), { target: { value: 'Plant CA' } })
  fireEvent.click(screen.getByText('common.createCA'))
  await screen.findByTestId('approval-sent')
  return handlers
}

describe('a CA creation held for approval', () => {
  it('says it waits, tells nothing created, and opens the request', async () => {
    const { onClose, onSuccess } = await createHeld()
    expect(screen.getByRole('status')).toHaveTextContent('approvals.sent.ca Plant CA Two pairs of eyes')
    expect(mocks.success).not.toHaveBeenCalled()
    expect(onSuccess).not.toHaveBeenCalled()
    fireEvent.click(screen.getByText('certificates.issueForm.resultViewApproval'))
    expect(onClose).toHaveBeenCalled()
    expect(screen.getByTestId('where')).toHaveTextContent('/approvals?id=41')
  })

  it('offers no way to the request to who may not read it', async () => {
    mocks.reads = false
    await createHeld()
    expect(screen.queryByText('certificates.issueForm.resultViewApproval')).toBeNull()
  })
})

describe('a cross-signing held for approval', () => {
  it('says it waits and tells nothing signed', async () => {
    mocks.getAll.mockResolvedValue({ data: [{ id: 5, name: 'Root A', common_name: 'Root A', status: 'Active', has_private_key: true, is_root: true }] })
    mocks.crossSign.mockResolvedValue(HELD)
    mount(<CrossCertificatesSection ca={{ id: 9, name: 'Root B', common_name: 'Root B' }} canWrite />)
    fireEvent.click(await screen.findByText('crossCerts.sign'))
    const issuer = await screen.findByLabelText('crossCerts.signIssuer')
    await waitFor(() => expect(issuer.querySelector('option[value="5"]')).toBeTruthy())
    fireEvent.change(issuer, { target: { value: '5' } })
    fireEvent.submit(issuer.closest('form'))
    expect(await screen.findByRole('status')).toHaveTextContent('approvals.sent.cross Root B Two pairs of eyes')
    expect(mocks.success).not.toHaveBeenCalled()
    fireEvent.click(screen.getByText('common.close'))
    expect(screen.queryByTestId('cross-sign-dialog')).toBeNull()
  })
})
