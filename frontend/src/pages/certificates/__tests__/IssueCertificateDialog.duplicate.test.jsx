/**
 * #474: the issue dialog opened as a duplicate. The CA and the template are judged once their lists
 * are loaded (left empty with a note when the operator cannot use them), the form is not the
 * renewal of the source, the sole template is not applied in its place, and the operator's own
 * issuance draft survives.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { LABEL, P, field } from './issueFormTestUtils'
import { keepDraft, takeDraft } from '../issue/issueDrafts'
import { duplicateCertificate } from '../../../lib/duplicateCertificate'

const mocks = vi.hoisted(() => ({
  create: vi.fn(), getForCA: vi.fn(), getAll: vi.fn(), getEffective: vi.fn(),
  notify: { showSuccess: vi.fn(), showWarning: vi.fn(), showError: vi.fn(), showConfirm: vi.fn() },
}))

vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (key, params) => (params?.source ? `${key}(${params.source})` : key) }) }))
vi.mock('../../../contexts', () => ({ useNotification: () => mocks.notify }))
vi.mock('../../../hooks', () => ({ usePermission: () => ({ hasPermission: () => true }) }))
vi.mock('../../../services', () => ({
  certificatesService: { create: mocks.create },
  csrsService: {},
  casService: { getAll: vi.fn().mockResolvedValue({ data: [] }) },
  templatesService: { getAll: mocks.getAll, getForCA: mocks.getForCA },
  ekuService: { getKnown: vi.fn().mockResolvedValue({ data: { ekus: [] } }) },
  policiesService: { getEffective: mocks.getEffective },
  toolsService: {},
}))

import { IssueCertificateDialog } from '../IssueCertificateDialog'

const CAS = [
  { id: 3, refid: 'ab12', descr: 'Services CA', has_private_key: true },
  { id: 4, refid: 'cd34', descr: 'Other CA', has_private_key: true },
]
const TEMPLATE = {
  id: 7, name: 'Web', template_type: 'web_server', is_active: true, validity_days: 365,
  extensions_template: { extended_key_usage: ['serverAuth'] },
  custom_extensions: [{ oid: '1.3.6.1.4.1.32473.1', critical: false, value: '0500' }],
}
const CERT = {
  id: 42, cn: 'web.example.test', subject: 'O=Example,CN=web.example.test', caref: 'ab12', issuer_name: 'Services CA',
  template_id: 7, cert_type: 'server_cert', key_type: 'RSA 2048', key_algorithm: 'RSA', key_size: 2048,
  valid_from: '2026-01-01T00:00:00Z', valid_to: '2026-03-02T00:00:00Z',
  extensions: {
    key_usage: { usages: ['digitalSignature'] },
    extended_key_usage: { usages: [{ name: 'serverAuth', oid: '1.3.6.1.5.5.7.3.1' }, { name: 'clientAuth', oid: '1.3.6.1.5.5.7.3.2' }] },
    subject_alt_names: { entries: [{ type: 'DNS', value: 'web.example.test' }, { type: 'DNS', value: 'www.example.test' }] },
    other_extensions: [
      { oid: '1.3.6.1.4.1.32473.1', critical: false, value_hex: '0500', reserved: false },
      { oid: '1.3.6.1.4.1.32473.2', critical: true, value_hex: '0101ff', reserved: false },
    ],
  },
}

function renderDuplicate(cert = CERT) {
  const { initialData } = duplicateCertificate(cert)
  const onOpenChange = vi.fn()
  const view = render(
    <MemoryRouter>
      <IssueCertificateDialog open onOpenChange={onOpenChange} cas={CAS} initialData={initialData} />
    </MemoryRouter>,
  )
  return { ...view, onOpenChange }
}

const notes = () => screen.getByTestId('duplicate-note').textContent

describe('IssueCertificateDialog as a duplicate', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mocks.getForCA.mockResolvedValue({ data: [TEMPLATE] })
    mocks.getAll.mockResolvedValue({ data: [TEMPLATE] })
    mocks.create.mockResolvedValue({ data: { id: 43, cn: 'web.example.test' } })
    mocks.getEffective.mockResolvedValue({ data: { allowed_key_types: null } })
  })

  it('prefills the source, keeps its CA and template, and sends a new issuance', async () => {
    renderDuplicate()
    expect(screen.getByRole('heading', { level: 2 }).textContent).toBe(`${P}titleDuplicate`)
    await waitFor(() => expect(field(LABEL.template).value).toBe('7'))
    expect(field(LABEL.ca).value).toBe('3')
    expect(field(LABEL.cn).value).toBe('web.example.test')
    expect(field(LABEL.days).value).toBe('60')
    expect(notes()).toContain('certificates.duplicate.todayRules')
    expect(notes()).not.toContain('certificates.duplicate.notes.')
    fireEvent.click(screen.getByRole('button', { name: new RegExp(`${P}toReview`) }))
    await screen.findByTestId('issue-review')
    fireEvent.click(screen.getByTestId('issue-submit'))
    await waitFor(() => expect(mocks.create).toHaveBeenCalled())
    const body = mocks.create.mock.calls[0][0]
    expect(body).toMatchObject({
      ca_id: '3', template_id: 7, cn: 'web.example.test', organization: 'Example', key_type: 'rsa', key_size: '2048',
      validity_days: 60, key_usage: ['digitalSignature'], cert_type: 'server',
    })
    expect(body.san_dns).toEqual(['web.example.test', 'www.example.test'])
    expect(body.extra_ekus).toEqual(expect.arrayContaining(['1.3.6.1.5.5.7.3.1', '1.3.6.1.5.5.7.3.2']))
    // The template defines the first extension's OID: only the other one is the request's
    expect(body.custom_extensions).toEqual([{ oid: '1.3.6.1.4.1.32473.2', critical: true, value: '0101ff' }])
    expect(body).not.toHaveProperty('serial_number')
  })

  it('leaves the CA and the template empty with a note when they cannot be used, without the sole template', async () => {
    const other = { ...TEMPLATE, id: 99, name: 'Only one' }
    mocks.getAll.mockResolvedValue({ data: [other] })
    renderDuplicate({ ...CERT, caref: 'gone' })
    await waitFor(() => expect(notes()).toContain('certificates.duplicate.notes.template'))
    expect(notes()).toContain('certificates.duplicate.notes.ca')
    expect(field(LABEL.ca).value).toBe('')
    expect(field(LABEL.template).value).toBe('')
  })

  it('names the enrollment protocol of the source by its label', async () => {
    renderDuplicate({ ...CERT, source: 'est' })
    await waitFor(() => expect(field(LABEL.template).value).toBe('7'))
    expect(notes()).toContain('certificates.duplicate.notes.protocol(certificates.sourceEst)')
  })

  it('notes the template when the templates cannot be read', async () => {
    const refused = Object.assign(new Error('Forbidden'), { status: 403 })
    mocks.getForCA.mockRejectedValue(refused)
    mocks.getAll.mockRejectedValue(refused)
    renderDuplicate()
    await waitFor(() => expect(notes()).toContain('certificates.duplicate.notes.template'))
    expect(field(LABEL.ca).value).toBe('3')
  })

  it('says when the policies refuse the source key', async () => {
    mocks.getEffective.mockResolvedValue({ data: { allowed_key_types: ['EC-P256'] } })
    renderDuplicate()
    await waitFor(() => expect(notes()).toContain('certificates.duplicate.notes.keyReplaced'))
    expect(field(LABEL.key).value).toBe('EC-P256')
  })

  it('keeps the operator issuance draft apart', async () => {
    keepDraft('issue', { cn: 'my-own.example.test' })
    const { unmount } = renderDuplicate()
    await waitFor(() => expect(field(LABEL.template).value).toBe('7'))
    fireEvent.change(field(LABEL.cn), { target: { value: 'changed.example.test' } })
    unmount()
    expect(takeDraft('issue')).toMatchObject({ cn: 'my-own.example.test' })
  })
})
