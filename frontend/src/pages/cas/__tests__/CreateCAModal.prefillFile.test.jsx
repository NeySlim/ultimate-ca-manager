/**
 * #474: « Prefill from a file » in Create CA. The common name stays empty and is explained, the parent
 * is the one the server named by the AKI while it can sign, and the file carries no compliance profile.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'

const mocks = vi.hoisted(() => ({
  create: vi.fn(), prefill: vi.fn(), getProviders: vi.fn(), getEffective: vi.fn(),
  showSuccess: vi.fn(), showError: vi.fn(),
}))

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key, p) => (p ? `${key} ${JSON.stringify(p)}` : key) }),
}))
vi.mock('../../../services', () => ({
  casService: { create: mocks.create, prefill: mocks.prefill },
  certificatesService: {},
  hsmService: { getProviders: mocks.getProviders, getSigningKeys: vi.fn() },
  policiesService: { getEffective: (...a) => mocks.getEffective(...a) },
}))
vi.mock('../../../contexts', () => ({
  useNotification: () => ({ showSuccess: mocks.showSuccess, showError: mocks.showError }),
}))
vi.mock('../../../hooks', () => ({ useWebSocket: () => ({ muteToasts: vi.fn() }) }))
vi.mock('../../../lib/utils', () => ({
  extractData: (r) => r?.data ?? r,
  cn: (...a) => a.filter(Boolean).join(' '),
  downloadBlob: vi.fn(),
}))

import { CreateCAModal } from '../CreateCAModal'

const PEM = '-----BEGIN CERTIFICATE-----\nMIIBszCCAVmgAwIBAgIUQ2VydA==\n-----END CERTIFICATE-----'
// POST /cas/prefill of an intermediate whose AKI is the SKI of CA 3
const READ = {
  id: null, refid: null, name: 'Services CA', descr: 'Services CA', common_name: 'Services CA',
  type: 'intermediate', is_root: false, parent_id: 3, caref: 'root-ref', imported_from: 'manual',
  issuer: 'O=Example,CN=Example Root', subject: 'C=FR,O=Example,OU=PKI,CN=Services CA',
  key_type: 'EC-P384', key_algorithm: 'EC', key_size: 384, hash_algorithm: 'SHA-384',
  valid_from: '2026-01-01T00:00:00Z', valid_to: '2030-12-31T00:00:00Z', compliance_profile: null,
  name_constraints_permitted: [], name_constraints_excluded: [], path_length: null, url_slug: null,
  uses_hsm: false, signature_scheme: 'pkcs1v15', certs: 0, revoked: false,
  extensions: {
    basic_constraints: { ca: true, path_length: 0 },
    key_usage: { usages: ['digitalSignature', 'keyCertSign', 'cRLSign'] },
  },
}
const PARENT = { id: 3, name: 'Example Root', has_private_key: true, status: 'Active', type: 'root', key_type: 'RSA-4096' }

const makeFile = (content, name) => {
  const bytes = new TextEncoder().encode(content)
  const file = new File([bytes], name)
  file.arrayBuffer = async () => bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength)
  return file
}

async function openWithFile(read = READ, cas = [PARENT]) {
  mocks.prefill.mockResolvedValue({ data: read })
  const view = render(<CreateCAModal open onClose={vi.fn()} cas={cas} onSuccess={vi.fn()} />)
  fireEvent.click(screen.getByRole('button', { name: 'certificates.prefillFile.action' }))
  fireEvent.change(view.container.querySelector('[data-testid="prefill-file"] input[type="file"]'),
    { target: { files: [makeFile(PEM, 'issuing.pem')] } })
  await screen.findByTestId('duplicate-ca-note')
}

describe('CreateCAModal prefilled from a file', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mocks.getProviders.mockResolvedValue({ data: [] })
    mocks.getEffective.mockResolvedValue({ data: {} })
    mocks.create.mockResolvedValue({ data: { id: 99 } })
  })

  it('leaves the common name empty and explained, fills the rest and the parent named by the AKI', async () => {
    await openWithFile()
    expect(mocks.prefill).toHaveBeenCalledWith(`${PEM}\n`)
    const cn = screen.getByLabelText('common.commonName (CN)')
    expect(cn).toHaveValue('')
    expect(cn).toHaveAccessibleDescription('cas.duplicate.cnHint')
    const notice = screen.getByTestId('duplicate-ca-note')
    expect(notice).toHaveTextContent('cas.duplicate.fromFile {"file":"issuing.pem"}')
    expect(notice).toHaveTextContent('cas.duplicate.cnWhy')
    expect(screen.getByLabelText('common.type')).toHaveValue('intermediate')
    expect(screen.getByLabelText('cas.parentCA')).toHaveValue('3')
    expect(screen.getByLabelText('common.organization (O)')).toHaveValue('Example')
    expect(screen.getByLabelText('common.orgUnit (OU)')).toHaveValue('PKI')
  })

  it('sends the new common name, and no compliance profile of its own', async () => {
    await openWithFile()
    fireEvent.change(screen.getByLabelText('common.commonName (CN)'), { target: { value: 'Services CA 2' } })
    fireEvent.click(screen.getByText('common.createCA'))
    await waitFor(() => expect(mocks.create).toHaveBeenCalled())
    const body = mocks.create.mock.calls[0][0]
    expect(body).toMatchObject({ commonName: 'Services CA 2', organization: 'Example', type: 'intermediate', parentCAId: '3' })
    // The form's default applies: the request names no profile rather than « none »
    expect(body).not.toHaveProperty('complianceProfile')
  })

  it('leaves the parent empty with a line in the notice when the server named none', async () => {
    await openWithFile({ ...READ, parent_id: null, caref: null })
    expect(screen.getByLabelText('cas.parentCA')).toHaveValue('')
    const items = within(screen.getByTestId('duplicate-ca-note')).getAllByRole('listitem').map((li) => li.textContent)
    expect(items).toContain('cas.duplicate.notes.parentFromFile {"name":"Example Root"}')
  })
})
