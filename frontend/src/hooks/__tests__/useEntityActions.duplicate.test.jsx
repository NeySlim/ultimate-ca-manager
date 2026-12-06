/**
 * #474: Duplicate and Create template from certificate, two actions of a certificate. Duplicate opens
 * the issue dialog prefilled, never as this certificate's renewal; both are hidden for a CA
 * certificate; Duplicate follows write:certificates on any CA, not on this certificate's own.
 */
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const authState = vi.hoisted(() => ({ permissions: [], caScopes: {} }))
const services = vi.hoisted(() => ({
  getById: vi.fn(), templatesGetAll: vi.fn(), templatesCreate: vi.fn(),
}))
const notify = vi.hoisted(() => ({
  showSuccess: vi.fn(), showError: vi.fn(), showWarning: vi.fn(), showConfirm: vi.fn(), showPrompt: vi.fn(),
}))
const issueProps = vi.hoisted(() => ({ last: null }))

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key, p) => (key === 'templates.fromCertificate.defaultName' ? `Modèle ${p.cn}` : key), i18n: { language: 'en' } }),
  initReactI18next: { type: '3rdParty', init: () => {} },
  Trans: ({ children }) => children,
}))
vi.mock('../../contexts', () => ({
  useNotification: () => notify,
  useMobile: () => ({ isMobile: false, isTablet: false }),
}))
vi.mock('../../contexts/AuthContext', () => ({
  useAuth: () => ({ permissions: authState.permissions, caScopes: authState.caScopes }),
}))
vi.mock('../../components/CertificateLintModal', () => ({ CertificateLintModal: () => null }))
vi.mock('../useCertificateCa', () => ({ useCertificateCaId: () => 5 }))
vi.mock('../../services', async (orig) => ({
  ...(await orig()),
  certificatesService: { ...((await orig()).certificatesService), getById: services.getById },
  templatesService: { getAll: services.templatesGetAll, create: services.templatesCreate },
}))
vi.mock('../../services/eku.service', () => ({
  ekuService: { getKnown: vi.fn().mockResolvedValue({ data: { ekus: [] } }) },
}))

import { ActionsHarness } from '../../test/ActionsHarness'

function IssueStub(props) {
  issueProps.last = props
  return <div data-testid="issue-stub">{props.mode}</div>
}

const CERT = {
  id: 4, cn: 'web.example.test', common_name: 'web.example.test', subject: 'O=Example,CN=web.example.test',
  caref: 'ab12', issuer_name: 'Services CA', key_type: 'RSA 2048', key_algorithm: 'RSA', key_size: 2048,
  valid_from: '2026-01-01T00:00:00Z', valid_to: '2026-03-02T00:00:00Z', has_private_key: true, revoked: false,
  extensions: {
    basic_constraints: { ca: false },
    key_usage: { usages: ['digitalSignature'] },
    extended_key_usage: { usages: [{ name: 'serverAuth', oid: '1.3.6.1.5.5.7.3.1' }] },
    subject_alt_names: { entries: [{ type: 'DNS', value: 'web.example.test' }] },
  },
}
const CA_CERT = { ...CERT, id: 5, extensions: { basic_constraints: { ca: true } } }

const renderActions = (entity) => render(<ActionsHarness entity={entity} dialogs={{ Issue: IssueStub }} />)

beforeEach(() => {
  authState.permissions = ['read:certificates', 'write:certificates', 'write:templates']
  authState.caScopes = {}
  issueProps.last = null
  Object.values(services).forEach((fn) => fn.mockReset())
  Object.values(notify).forEach((fn) => fn.mockReset())
  services.templatesGetAll.mockResolvedValue({ data: [{ id: 1, name: 'Modèle web.example.test' }] })
})

describe('Duplicate', () => {
  it('opens the issue dialog in issuance mode with the prefill, without the certificate', async () => {
    renderActions(CERT)
    fireEvent.click(screen.getByText('certificates.duplicate.action'))
    expect(await screen.findByTestId('issue-stub')).toHaveTextContent('issue')
    expect(issueProps.last.certificate).toBeUndefined()
    expect(issueProps.last.initialData).toMatchObject({
      cn: 'web.example.test', organization: 'Example', key_type: 'rsa', key_size: '2048', validity_days: 60,
      key_usage: ['digitalSignature'], cert_type: 'server', duplicate: { ca_ref: 'ab12' },
    })
    expect(services.getById).not.toHaveBeenCalled()
  })

  it('reads the detail first when the entity is a list row without extensions', async () => {
    const { extensions: _drop, ...row } = CERT
    services.getById.mockResolvedValue({ data: CERT })
    renderActions(row)
    fireEvent.click(screen.getByText('certificates.duplicate.action'))
    await screen.findByTestId('issue-stub')
    expect(services.getById).toHaveBeenCalledWith(4)
    expect(issueProps.last.initialData.sans).toEqual([{ type: 'dns', value: 'web.example.test' }])
  })

  it('says why when a list row turns out to be a CA certificate', async () => {
    const { extensions: _drop, ...row } = CA_CERT
    services.getById.mockResolvedValue({ data: CA_CERT })
    renderActions(row)
    fireEvent.click(screen.getByText('certificates.duplicate.action'))
    await waitFor(() => expect(notify.showWarning).toHaveBeenCalledWith('certificates.duplicate.notForCa'))
    fireEvent.click(screen.getByText('templates.fromCertificate.action'))
    await waitFor(() => expect(notify.showWarning).toHaveBeenCalledTimes(2))
    expect(screen.queryByTestId('issue-stub')).toBeNull()
    expect(services.templatesGetAll).not.toHaveBeenCalled()
  })

  it('is offered to an operator who may issue on another CA only', () => {
    authState.permissions = ['read:certificates']
    authState.caScopes = { 'write:certificates': [9] }
    renderActions(CERT)
    expect(screen.getByText('certificates.duplicate.action')).toBeTruthy()
    // Renaming this certificate is judged on its own CA (5), where the operator has no right
    expect(screen.queryByText('certificates.rename')).toBeNull()
  })

  it('is not offered without write:certificates anywhere, nor for a CA certificate', () => {
    authState.permissions = ['read:certificates', 'write:templates']
    const { unmount } = renderActions(CERT)
    expect(screen.queryByText('certificates.duplicate.action')).toBeNull()
    unmount()
    authState.permissions = ['*']
    renderActions(CA_CERT)
    expect(screen.queryByText('certificates.duplicate.action')).toBeNull()
    expect(screen.queryByText('templates.fromCertificate.action')).toBeNull()
  })
})

describe('Create template from certificate', () => {
  it('follows write:templates', () => {
    authState.permissions = ['read:certificates', 'write:certificates']
    renderActions(CERT)
    expect(screen.queryByText('templates.fromCertificate.action')).toBeNull()
  })

  it('seeds the editor, and creates only on save', async () => {
    services.templatesCreate.mockResolvedValue({ data: { id: 12 } })
    renderActions(CERT)
    fireEvent.click(screen.getByText('templates.fromCertificate.action'))
    const name = await screen.findByLabelText('templates.templateName', {}, { timeout: 4000 })
    expect(name.value).toBe('Modèle web.example.test (2)')
    expect(screen.getByTestId('template-from-cert-note').textContent).toContain('templates.fromCertificate.sanTypes')
    expect(services.templatesCreate).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: 'common.create' }))
    await waitFor(() => expect(services.templatesCreate).toHaveBeenCalledTimes(1))
    const sent = services.templatesCreate.mock.calls[0][0]
    expect(sent).not.toHaveProperty('id')
    expect(sent).toMatchObject({
      name: 'Modèle web.example.test (2)', template_type: 'web_server', key_type: 'RSA-2048', validity_days: 60,
      dn_template: { O: 'Example', CN: '', emailAddress: '' }, enforce_san_types: true,
    })
    expect(sent.extensions_template).toMatchObject({ key_usage: ['digitalSignature'], extended_key_usage: ['serverAuth'], san_types: ['dns'] })
    await waitFor(() => expect(screen.queryByTestId('template-from-cert-dialog')).toBeNull())
  })
})
