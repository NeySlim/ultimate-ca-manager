/** The toasts and confirmations of useEntityActions resolve to keys every locale defines. */
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import fr from '../../i18n/locales/fr.json'

// A missing key surfaces as the key itself, never as the English fallback
const lookup = (key) => key.split('.').reduce((node, part) => (node == null ? node : node[part]), fr)
vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key, vars) => (typeof lookup(key) === 'string' ? lookup(key).replace(/{{(\w+)}}/g, (_, k) => vars?.[k] ?? `{{${k}}}`) : key) }),
  initReactI18next: { type: '3rdParty', init: () => {} },
  Trans: ({ children }) => children,
}))
const notify = vi.hoisted(() => ({
  showSuccess: vi.fn(), showError: vi.fn(), showWarning: vi.fn(),
  showConfirm: vi.fn(), showPrompt: vi.fn(),
}))
const svc = vi.hoisted(() => ({
  certs: { delete: vi.fn(), revoke: vi.fn(), renew: vi.fn(), export: vi.fn() },
  cas: { delete: vi.fn(), revoke: vi.fn(), export: vi.fn() },
  users: { delete: vi.fn(), revoke: vi.fn(), export: vi.fn() },
  trust: { delete: vi.fn(), export: vi.fn() },
}))
vi.mock('../../contexts', () => ({
  useNotification: () => notify,
  useMobile: () => ({ isMobile: false, isTablet: false }),
}))
vi.mock('../../contexts/AuthContext', () => ({ useAuth: () => ({ permissions: ['*'] }) }))
vi.mock('../../components/CertificateLintModal', () => ({ CertificateLintModal: () => null }))
vi.mock('../../pages/certificates/dialogs/RevokeDialog', () => ({
  RevokeDialog: ({ open, onConfirm }) => (open
    ? <button type="button" onClick={() => onConfirm('keyCompromise', {})}>confirm-revoke</button>
    : null),
}))
vi.mock('../../services', async (orig) => ({
  ...(await orig()),
  certificatesService: svc.certs,
  casService: svc.cas,
  userCertificatesService: svc.users,
  truststoreService: svc.trust,
}))

import { ActionsHarness } from '../../test/ActionsHarness'

const ALLOW = { canWrite: () => true, canDelete: () => true, hasPermission: () => true }
const CERT = {
  id: 4, common_name: 'web.example.com', subject: 'CN=web.example.com', serial_number: '42',
  status: 'valid', revoked: false, has_private_key: true,
  valid_from: '2025-01-01T00:00:00Z', valid_to: '2030-01-01T00:00:00Z',
}
const EXPIRED = { ...CERT, status: 'expired' }

const revoke = async (type = 'certificate') => {
  render(<ActionsHarness type={type} entity={CERT} permissions={ALLOW} />)
  fireEvent.click(screen.getByText(fr.common.revoke))
  fireEvent.click(await screen.findByText('confirm-revoke'))
}

beforeEach(() => {
  vi.clearAllMocks()
  notify.showConfirm.mockResolvedValue(true)
  notify.showPrompt.mockResolvedValue('')
})

describe('translated messages of the entity actions', () => {
  it('reports a revoked certificate in the locale', async () => {
    svc.certs.revoke.mockResolvedValue({ data: { id: 4, revoked: true } })
    await revoke()
    await waitFor(() => expect(notify.showSuccess).toHaveBeenCalledWith(fr.messages.success.other.revoked))
  })

  it('reports a revoked user certificate in the locale', async () => {
    svc.users.revoke.mockResolvedValue({ data: { id: 4 } })
    await revoke('user_certificate')
    await waitFor(() => expect(notify.showSuccess).toHaveBeenCalledWith(fr.messages.success.other.revoked))
  })

  it('reports a failed revocation in the locale', async () => {
    svc.certs.revoke.mockRejectedValue(new Error(''))
    await revoke()
    await waitFor(() => expect(notify.showError).toHaveBeenCalledWith(fr.messages.errors.revokeFailed.certificate))
  })

  it('lists the violations of a revocation the CA/Browser Forum mode refuses, not one English line', async () => {
    svc.certs.revoke.mockRejectedValue(Object.assign(new Error('Refused by the CA/Browser Forum mode'), {
      status: 400, data: { type: 'urn:ucm:problem:cabf-refused', details: { br_version: '2.3.2', violations: [
        { section: '7.2.2', code: 'cabf.revocation_reason', message: 'reason refused', params: { reason: 'x', reasons: 'y' } }] } },
    }))
    await revoke()
    await waitFor(() => expect(notify.showConfirm).toHaveBeenCalled())
    expect(notify.showConfirm.mock.calls[0][1]).toMatchObject({ title: fr.cabf.refused.title })
    expect(notify.showError).not.toHaveBeenCalled()
  })

  // Renewal goes through the issue form: Configure, then Review, where alone it is sent
  const renewThroughForm = async () => {
    render(<ActionsHarness entity={CERT} permissions={ALLOW} />)
    fireEvent.click(screen.getByText(fr.common.renew))
    fireEvent.click(await screen.findByRole('button', { name: new RegExp(fr.certificates.issueForm.toReview) }))
    fireEvent.click(await screen.findByTestId('issue-submit'))
  }

  it('reports a renewed certificate in the locale', async () => {
    svc.certs.renew.mockResolvedValue({ data: { id: 5 } })
    await renewThroughForm()
    // The result screen of the dialog says it, in the locale
    const said = fr.certificates.issueForm.result.renewed
    expect(said.title).toEqual(expect.any(String))
    expect((await screen.findByTestId('issue-result')).textContent).toContain(said.title)
    expect(screen.getByRole('heading', { level: 2 }).textContent).toBe(said.head)
  })

  it('reports a failed renewal in the locale, in the Review step', async () => {
    svc.certs.renew.mockRejectedValue(new Error(''))
    await renewThroughForm()
    expect((await screen.findByRole('alert')).textContent).toContain(fr.common.operationFailed)
  })

  it.each([
    ['certificate', EXPIRED, fr.confirmDelete.effect.certificate, EXPIRED.common_name],
    ['ca', { id: 9, common_name: 'Sub CA', type: 'intermediate', has_private_key: true }, fr.confirmDelete.effect.ca, 'Sub CA'],
    ['truststore', { id: 1, name: 'root' }, fr.confirmDelete.effect.truststore, 'root'],
  ])('names the %s it deletes and what goes with it, in the locale', async (type, entity, effect, name) => {
    notify.showConfirm.mockResolvedValue(false)
    render(<ActionsHarness type={type} entity={entity} permissions={ALLOW} />)
    fireEvent.click(screen.getByRole('button', { name: fr.common.delete }))
    await waitFor(() => expect(notify.showConfirm).toHaveBeenCalled())
    expect(notify.showConfirm.mock.calls[0][0]).toBe(effect)
    expect(notify.showConfirm.mock.calls[0][1].title).toBe(`Supprimer « ${name} » ?`)
  })
})
