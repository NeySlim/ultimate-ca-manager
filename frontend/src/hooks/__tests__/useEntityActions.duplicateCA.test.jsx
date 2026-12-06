/**
 * #474: Duplicate of a CA opens the creation form prefilled from it, offered to whoever may create a
 * CA (write:cas, the right of the Create CA button), whatever the CA's state: revoked, expired, keyless.
 */
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const authState = vi.hoisted(() => ({ permissions: [], caScopes: {} }))
const services = vi.hoisted(() => ({ getById: vi.fn() }))
const modal = vi.hoisted(() => ({ last: null }))

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key) => key, i18n: { language: 'en' } }),
  initReactI18next: { type: '3rdParty', init: () => {} },
  Trans: ({ children }) => children,
}))
vi.mock('../../contexts', () => ({
  useNotification: () => ({ showSuccess: vi.fn(), showError: vi.fn(), showWarning: vi.fn(), showConfirm: vi.fn(), showPrompt: vi.fn() }),
  useMobile: () => ({ isMobile: false, isTablet: false }),
}))
vi.mock('../../contexts/AuthContext', () => ({
  useAuth: () => ({ permissions: authState.permissions, caScopes: authState.caScopes }),
}))
vi.mock('../../components/CertificateLintModal', () => ({ CertificateLintModal: () => null }))
vi.mock('../../services', async (orig) => ({
  ...(await orig()),
  casService: { ...((await orig()).casService), getById: services.getById },
}))
vi.mock('../../pages/cas/CreateCAModal', () => ({
  CreateCAModal: (props) => {
    modal.last = props
    return props.open ? <div data-testid="create-ca-stub">{props.initialData?.type}</div> : null
  },
}))

import { ActionsHarness } from '../../test/ActionsHarness'

const CA = {
  id: 12, name: 'Services CA', common_name: 'Services CA', type: 'intermediate', is_root: false, parent_id: 3,
  subject: 'O=Example,CN=Services CA', issuer: 'CN=Example Root', key_type: 'EC-P256', has_private_key: true,
  valid_from: '2026-01-01T00:00:00Z', valid_to: '2030-12-31T00:00:00Z', status: 'Active',
  extensions: { basic_constraints: { ca: true }, key_usage: { usages: ['keyCertSign', 'cRLSign'] } },
}
const LIST = [{ id: 3, name: 'Example Root', has_private_key: true, status: 'Active' }]

const renderActions = (entity, extra = {}) => render(<ActionsHarness type="ca" entity={entity} cas={LIST} {...extra} />)

beforeEach(() => {
  authState.permissions = ['read:cas', 'write:cas']
  authState.caScopes = {}
  modal.last = null
  services.getById.mockReset()
})

describe('Duplicate of a CA', () => {
  it('opens the creation form prefilled from the CA, with its CN empty and the CA list', async () => {
    renderActions(CA)
    fireEvent.click(screen.getByText('certificates.duplicate.action'))
    expect(await screen.findByTestId('create-ca-stub')).toHaveTextContent('intermediate')
    expect(modal.last.cas).toBe(LIST)
    expect(modal.last.initialData).toMatchObject({
      type: 'intermediate', subject: { cn: '', organization: 'Example' }, duplicate: { id: 12, parent_id: 3 },
    })
    expect(services.getById).not.toHaveBeenCalled()
  })

  it('reads the detail first when the entity is a list row without extensions', async () => {
    const { extensions: _drop, ...row } = CA
    services.getById.mockResolvedValue({ data: CA })
    renderActions(row)
    fireEvent.click(screen.getByText('certificates.duplicate.action'))
    await screen.findByTestId('create-ca-stub')
    expect(services.getById).toHaveBeenCalledWith(12)
    expect(modal.last.initialData.keyUsage).toEqual(['keyCertSign', 'cRLSign'])
  })

  it('opens the new CA once created, and closes the form', async () => {
    const onOpenEntity = vi.fn()
    renderActions(CA, { onOpenEntity })
    fireEvent.click(screen.getByText('certificates.duplicate.action'))
    await screen.findByTestId('create-ca-stub')
    modal.last.onClose()
    modal.last.onSuccess({ id: 77 })
    expect(onOpenEntity).toHaveBeenCalledWith('ca', 77)
    await waitFor(() => expect(screen.queryByTestId('create-ca-stub')).toBeNull())
  })

  it('is offered for a revoked, expired or keyless CA', () => {
    renderActions({ ...CA, revoked: true, status: 'Revoked', has_private_key: false, certificate_only: true })
    expect(screen.getByText('certificates.duplicate.action')).toBeTruthy()
  })

  it('is not offered without write:cas, the right to create a CA', () => {
    authState.permissions = ['read:cas', 'write:certificates', 'write:templates']
    renderActions(CA)
    expect(screen.queryByText('certificates.duplicate.action')).toBeNull()
  })
})
