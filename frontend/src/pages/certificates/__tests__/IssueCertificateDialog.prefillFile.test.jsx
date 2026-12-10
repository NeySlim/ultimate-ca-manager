/**
 * #474: « Prefill from a file » in the issue dialog. The file's detail fills the form as a duplicate
 * does; its CA is the one the server named by the AKI when the operator may issue from it, else empty
 * with a line in the notice; a file of several certificates is said to be read for its first.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { LABEL, P, field } from './issueFormTestUtils'

const mocks = vi.hoisted(() => ({
  create: vi.fn(), prefill: vi.fn(), getForCA: vi.fn(), getAll: vi.fn(), getEffective: vi.fn(), casGetAll: vi.fn(),
  notify: { showSuccess: vi.fn(), showWarning: vi.fn(), showError: vi.fn(), showConfirm: vi.fn() },
}))

vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (key, params) => (params?.file ? `${key}(${params.file})` : key) }) }))
vi.mock('../../../contexts', () => ({ useNotification: () => mocks.notify }))
vi.mock('../../../hooks', () => ({ usePermission: () => ({ hasPermission: () => true }) }))
vi.mock('../../../services', () => ({
  certificatesService: { create: mocks.create, prefill: mocks.prefill },
  csrsService: {},
  casService: { getAll: mocks.casGetAll },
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
const PEM = '-----BEGIN CERTIFICATE-----\nMIIBszCCAVmgAwIBAgIUQ2VydA==\n-----END CERTIFICATE-----'
// POST /certificates/prefill: the detail shape, nothing of a stored row
const READ = {
  id: null, refid: null, cn: 'web.example.test', subject: 'O=Example,CN=web.example.test', caref: 'ab12',
  issuer_name: 'Services CA', template_id: null, cert_type: null, source: 'import',
  key_type: 'RSA 2048', key_algorithm: 'RSA', key_size: 2048, serial_number: '1234567',
  valid_from: '2026-01-01T00:00:00Z', valid_to: '2026-03-02T00:00:00Z', chain_status: null,
  extensions: {
    basic_constraints: { ca: false },
    key_usage: { usages: ['digitalSignature'] },
    extended_key_usage: { usages: [{ name: 'serverAuth', oid: '1.3.6.1.5.5.7.3.1' }] },
    subject_alt_names: { entries: [{ type: 'DNS', value: 'web.example.test' }] },
  },
}

const makeFile = (content, name) => {
  const bytes = new TextEncoder().encode(content)
  const file = new File([bytes], name)
  file.arrayBuffer = async () => bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength)
  return file
}

const dialog = (props) => (
  <MemoryRouter>
    <IssueCertificateDialog open onOpenChange={vi.fn()} cas={CAS} {...props} />
  </MemoryRouter>
)

function openWithFile(content = PEM, name = 'web.pem', props = {}) {
  const view = render(dialog(props))
  fireEvent.click(screen.getByRole('button', { name: 'certificates.prefillFile.action' }))
  fireEvent.change(view.container.querySelector('[data-testid="prefill-file"] input[type="file"]'),
    { target: { files: [makeFile(content, name)] } })
  return view
}

const notes = () => screen.getByTestId('duplicate-note').textContent

describe('IssueCertificateDialog prefilled from a file', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mocks.getForCA.mockResolvedValue({ data: [] })
    mocks.getAll.mockResolvedValue({ data: [] })
    mocks.create.mockResolvedValue({ data: { id: 43, cn: 'web.example.test' } })
    mocks.getEffective.mockResolvedValue({ data: { allowed_key_types: null } })
    mocks.prefill.mockResolvedValue({ data: READ })
    mocks.casGetAll.mockResolvedValue({ data: [] })
  })

  it('keeps the file\'s CA when the opener lists its CAs only after the file was read', async () => {
    mocks.casGetAll.mockReturnValue(new Promise(() => {}))
    const view = openWithFile(PEM, 'web.pem', { cas: [], casListed: false })
    await waitFor(() => expect(field(LABEL.cn).value).toBe('web.example.test'))
    expect(field(LABEL.ca).value).toBe('')
    view.rerender(dialog({ cas: CAS, casListed: true }))
    await waitFor(() => expect(field(LABEL.ca).value).toBe('3'))
    expect(notes()).not.toContain('certificates.duplicate.notes.caFromFile')
  })

  it('fills the form from the file, keeps the CA named by its AKI and issues a new certificate', async () => {
    openWithFile()
    await waitFor(() => expect(field(LABEL.cn).value).toBe('web.example.test'))
    expect(mocks.prefill).toHaveBeenCalledWith(`${PEM}\n`)
    await waitFor(() => expect(field(LABEL.ca).value).toBe('3'))
    expect(field(LABEL.days).value).toBe('60')
    expect(screen.getByRole('heading', { level: 2 }).textContent).toBe(`${P}titleIssue`)
    expect(screen.getByText(`${P}subtitleFromFile(web.pem)`)).toBeTruthy()
    expect(notes()).toContain('certificates.duplicate.fromFile(web.pem)')
    expect(notes()).not.toContain('certificates.duplicate.notes.')
    fireEvent.click(screen.getByRole('button', { name: new RegExp(`${P}toReview`) }))
    await screen.findByTestId('issue-review')
    fireEvent.click(screen.getByTestId('issue-submit'))
    await waitFor(() => expect(mocks.create).toHaveBeenCalled())
    const body = mocks.create.mock.calls[0][0]
    expect(body).toMatchObject({ ca_id: '3', cn: 'web.example.test', organization: 'Example', key_type: 'rsa', key_size: '2048' })
    expect(body.san_dns).toEqual(['web.example.test'])
    expect(JSON.stringify(body)).not.toMatch(/1234567|serial/)
  })

  it('leaves the CA empty, said as a file\'s, and says only the first certificate is read', async () => {
    mocks.prefill.mockResolvedValue({ data: { ...READ, caref: null } })
    openWithFile(`${PEM}\n${PEM}\n`, 'chain.pem')
    await waitFor(() => expect(notes()).toContain('certificates.duplicate.notes.caFromFile'))
    expect(notes()).toContain('certificates.duplicate.notes.firstOfMany')
    expect(field(LABEL.ca).value).toBe('')
  })
})
