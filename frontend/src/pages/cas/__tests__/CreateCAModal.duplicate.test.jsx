/**
 * #474: the creation form prefilled from a CA (Duplicate). The common name stays empty and is pointed
 * out, the parent is kept only while it can sign, the notice lists what is not carried over, and the
 * request carries the source's settings and the policy settings the form has no field for.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'
import { duplicateCA } from '../../../lib/duplicateCertificate'

const mocks = vi.hoisted(() => ({
  create: vi.fn(),
  getProviders: vi.fn(),
  getEffective: vi.fn(),
  showSuccess: vi.fn(),
  showError: vi.fn(),
}))

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key, p) => (p ? `${key} ${JSON.stringify(p)}` : key) }),
}))

vi.mock('../../../services', () => ({
  casService: { create: mocks.create },
  hsmService: { getProviders: mocks.getProviders, getSigningKeys: vi.fn() },
  policiesService: { getEffective: (...a) => mocks.getEffective(...a) },
}))

vi.mock('../../../contexts', () => ({
  useNotification: () => ({ showSuccess: mocks.showSuccess, showError: mocks.showError }),
}))

vi.mock('../../../hooks', () => ({
  useWebSocket: () => ({ muteToasts: vi.fn() }),
}))

vi.mock('../../../lib/utils', () => ({
  extractData: (r) => r?.data ?? r,
  cn: (...a) => a.filter(Boolean).join(' '),
  downloadBlob: vi.fn(),
}))

import { CreateCAModal } from '../CreateCAModal'

const SOURCE = {
  id: 12, name: 'Services CA', type: 'intermediate', is_root: false, parent_id: 3,
  issuer: 'O=Example,CN=Example Root', imported_from: 'generated',
  subject: 'C=FR,ST=Ile-de-France,L=Paris,O=Example,OU=PKI,CN=Services CA',
  key_type: 'EC-P384', valid_from: '2026-01-01T00:00:00Z', valid_to: '2030-12-31T00:00:00Z',
  hash_algorithm: 'SHA-384', path_length: 0, url_slug: 'services-ca',
  name_constraints_permitted: [{ type: 'dns', value: 'example.test' }], name_constraints_excluded: [],
  signature_scheme: 'pkcs1v15', compliance_profile: null,
  inhibit_any_policy: 0, policy_constraints_require: 1,
  ocsp_enabled: true, ocsp_url: 'http://pki.example.test/ocsp',
  extensions: {
    // Not the intermediate default (which adds digitalSignature): the source's own bits stand
    key_usage: { usages: ['keyCertSign', 'cRLSign'] },
    extended_key_usage: { usages: [{ name: 'serverAuth', oid: '1.3.6.1.5.5.7.3.1' }] },
  },
}
const PARENT = { id: 3, name: 'Example Root', has_private_key: true, status: 'Active', type: 'root', key_type: 'RSA-4096' }

const open = (source = SOURCE, cas = [PARENT], { providers = [], effective = {} } = {}) => {
  mocks.getProviders.mockResolvedValue({ data: providers })
  mocks.getEffective.mockResolvedValue({ data: effective })
  mocks.create.mockResolvedValue({ data: { id: 99 } })
  render(<CreateCAModal open onClose={vi.fn()} cas={cas} onSuccess={vi.fn()} initialData={duplicateCA(source).initialData} />)
}

const submitted = async () => {
  fireEvent.click(screen.getByText('common.createCA'))
  await waitFor(() => expect(mocks.create).toHaveBeenCalled())
  return mocks.create.mock.calls[0][0]
}

describe('CreateCAModal prefilled from a CA', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mocks.getEffective.mockResolvedValue({ data: {} })
  })

  it('leaves the common name empty, required, focused and explained', () => {
    open()
    const cn = screen.getByLabelText('common.commonName (CN)')
    expect(cn).toHaveValue('')
    expect(cn).toBeRequired()
    expect(cn).toHaveAttribute('data-autofocus')
    expect(cn).toHaveAccessibleDescription('cas.duplicate.cnHint')
    expect(screen.getByTestId('duplicate-ca-note')).toHaveTextContent('cas.duplicate.cnWhy')
  })

  it('fills the type, the parent, the subject, the key, the duration and the certificate profile', async () => {
    open()
    await waitFor(() => expect(mocks.getProviders).toHaveBeenCalled())
    expect(screen.getByLabelText('common.type')).toHaveValue('intermediate')
    expect(screen.getByLabelText('cas.parentCA')).toHaveValue('3')
    expect(screen.getByLabelText('common.organization (O)')).toHaveValue('Example')
    expect(screen.getByLabelText('common.orgUnit (OU)')).toHaveValue('PKI')
    expect(screen.getByLabelText('common.country (C)')).toHaveValue('FR')
    expect(screen.getByLabelText('common.keyAlgorithm')).toHaveValue('ECDSA')
    expect(screen.getByLabelText('common.keySize')).toHaveValue('secp384r1')
    expect(screen.getByLabelText('common.validityPeriod')).toHaveValue('5')
    expect(screen.getByLabelText('cas.pathLength')).toHaveValue(0)
    expect(screen.getByLabelText('cas.create.ekuServerAuth')).toBeChecked()
  })

  it('carries the tag of the source, the known ones suggested, and sends none when it is cleared (#499)', async () => {
    open({ ...SOURCE, tag: 'Client A', effective_tag: 'Client A' }, [{ ...PARENT, effective_tag: 'Prod' }])
    const field = screen.getByLabelText('cas.tag.label')
    expect(field).toHaveValue('Client A')
    expect([...document.getElementById(field.getAttribute('list')).options].map((o) => o.value)).toEqual(['Prod'])
    fireEvent.change(screen.getByLabelText('common.commonName (CN)'), { target: { value: 'Services CA 2' } })
    expect((await submitted()).tag).toBe('Client A')
    mocks.create.mockClear()
    fireEvent.change(field, { target: { value: '  ' } })
    expect(await submitted()).not.toHaveProperty('tag')
  })

  it('sends the source settings with the new common name and the policy settings the form has no field for', async () => {
    open()
    fireEvent.change(screen.getByLabelText('common.commonName (CN)'), { target: { value: 'Services CA 2' } })
    const body = await submitted()
    expect(body).toMatchObject({
      commonName: 'Services CA 2', organization: 'Example', organizationalUnit: 'PKI', country: 'FR',
      state: 'Ile-de-France', locality: 'Paris', type: 'intermediate', parentCAId: '3',
      keyAlgo: 'ECDSA', keySize: 'secp384r1', validityYears: 5, pathLength: 0, namedUrls: true,
      keyUsage: ['keyCertSign', 'cRLSign'], extendedKeyUsage: ['serverAuth'],
      nameConstraintsPermitted: [{ type: 'dns', value: 'example.test' }],
      inhibitAnyPolicy: 0, policyConstraintsRequire: 1,
    })
    // No profile on the source: none on the duplicate, not the instance default
    expect(body.complianceProfile).toBeNull()
    // The display name is the source's, like its CN: not copied
    expect(body.description).toBe('')
  })

  it('lists what is not carried over and what is kept without a field', () => {
    open()
    const notice = screen.getByTestId('duplicate-ca-note')
    expect(notice).toHaveTextContent('cas.duplicate.intro')
    const items = within(notice).getAllByRole('listitem').map((li) => li.textContent)
    expect(items).toContain('cas.duplicate.notes.ocsp {"url":"http://pki.example.test/ocsp"}')
    expect(notice).toHaveTextContent('inhibitAnyPolicy 0')
    expect(notice).toHaveTextContent('requireExplicitPolicy 1')
  })

  it('leaves the parent empty, with a line in the notice, when it can no longer sign', () => {
    open(SOURCE, [{ ...PARENT, revoked: true, status: 'Revoked' }])
    expect(screen.getByLabelText('cas.parentCA')).toHaveValue('')
    expect(screen.getByText('common.createCA')).toBeDisabled()
    const items = within(screen.getByTestId('duplicate-ca-note')).getAllByRole('listitem').map((li) => li.textContent)
    expect(items).toContain('cas.duplicate.notes.parent {"name":"Example Root"}')
  })

  it('an HSM key whose provider is gone is generated locally, and the notice says so', async () => {
    open({ ...SOURCE, uses_hsm: true, hsm_provider_id: 4, hsm_provider_name: 'Token' })
    await waitFor(() => expect(screen.getByTestId('duplicate-ca-note'))
      .toHaveTextContent('cas.duplicate.notes.hsmProvider {"name":"Token"}'))
    expect(screen.getByLabelText('cas.create.keyStorageLocal')).toBeChecked()
  })

  it('an HSM key whose provider is still there is generated on it, under a new label', async () => {
    mocks.getProviders.mockResolvedValue({ data: [{ id: 4, name: 'Token', provider_type: 'pkcs11', enabled: true }] })
    mocks.create.mockResolvedValue({ data: { id: 99 } })
    render(<CreateCAModal open onClose={vi.fn()} cas={[PARENT]} onSuccess={vi.fn()}
      initialData={duplicateCA({ ...SOURCE, uses_hsm: true, hsm_provider_id: 4, hsm_provider_name: 'Token' }).initialData} />)
    await waitFor(() => expect(screen.getByLabelText('cas.create.keyStorageHsm')).toBeChecked())
    expect(screen.getByLabelText('cas.create.hsmProvider')).toHaveValue('4')
    expect(screen.getByLabelText('cas.create.hsmKeyAlgorithm')).toHaveValue('EC-P384')
    expect(screen.getByLabelText('cas.create.hsmKeyLabel')).toHaveValue('')
  })

  it('an intermediate keeps its whole extended key usage, serverAuth with clientAuth', async () => {
    open({ ...SOURCE, extensions: { ...SOURCE.extensions, extended_key_usage: { usages: [
      { name: 'serverAuth', oid: '1.3.6.1.5.5.7.3.1' }, { name: 'clientAuth', oid: '1.3.6.1.5.5.7.3.2' },
      { name: '1.3.6.1.4.1.32473.7', oid: '1.3.6.1.4.1.32473.7' }] } } })
    expect(screen.getByLabelText('cas.create.ekuServerAuth')).toBeChecked()
    // Named as the server names them; an OID the server cannot name shows in parentheses
    expect(screen.getByTestId('duplicate-ca-note')).toHaveTextContent('extendedKeyUsage clientAuth (1.3.6.1.4.1.32473.7)')
    fireEvent.change(screen.getByLabelText('common.commonName (CN)'), { target: { value: 'Services CA 2' } })
    const body = await submitted()
    expect(body.extendedKeyUsage).toEqual(['serverAuth', '1.3.6.1.5.5.7.3.2', '1.3.6.1.4.1.32473.7'])
  })

  it('a source without key usage keeps serverAuth ticked', async () => {
    open({ ...SOURCE, extensions: { extended_key_usage: SOURCE.extensions.extended_key_usage } })
    await waitFor(() => expect(mocks.getProviders).toHaveBeenCalled())
    expect(screen.getByLabelText('cas.create.ekuServerAuth')).toBeChecked()
    // Its key usage is an intermediate's default
    fireEvent.change(screen.getByLabelText('common.commonName (CN)'), { target: { value: 'Services CA 2' } })
    const body = await submitted()
    expect(body.keyUsage).toEqual(['digitalSignature', 'keyCertSign', 'cRLSign'])
  })

  it('a local key the policies refuse is replaced, and the notice says so', async () => {
    open({ ...SOURCE, key_type: 'EC-P384' }, [PARENT], { effective: { allowed_key_types: ['RSA-3072', 'RSA-4096'] } })
    await waitFor(() => expect(screen.getByLabelText('common.keyAlgorithm')).toHaveValue('RSA'))
    await waitFor(() => expect(screen.getByTestId('duplicate-ca-note'))
      .toHaveTextContent('certificates.duplicate.notes.keyReplaced {"key":"EC-P384"}'))
  })

  it('an HSM key whose algorithm the provider or the policies refuse is replaced, and the notice says so', async () => {
    open({ ...SOURCE, uses_hsm: true, hsm_provider_id: 4, hsm_provider_name: 'Token' }, [PARENT], {
      providers: [{ id: 4, name: 'Token', provider_type: 'pkcs11', enabled: true }],
      effective: { allowed_key_types: ['RSA-3072'] },
    })
    await waitFor(() => expect(screen.getByLabelText('cas.create.hsmKeyAlgorithm')).toHaveValue('RSA-3072'))
    // A select shows its first option before the effect that replaces the refused value and says it
    await waitFor(() => expect(screen.getByTestId('duplicate-ca-note'))
      .toHaveTextContent('cas.duplicate.notes.hsmAlgorithm {"key":"EC-P384"}'))
  })

  it('an HSM key whose provider is gone and whose algorithm the policies refuse locally: both said', async () => {
    open({ ...SOURCE, uses_hsm: true, hsm_provider_id: 4, hsm_provider_name: 'Token' }, [PARENT], {
      effective: { allowed_key_types: ['RSA-3072'] },
    })
    const notice = screen.getByTestId('duplicate-ca-note')
    await waitFor(() => expect(notice).toHaveTextContent('cas.duplicate.notes.hsmProvider {"name":"Token"}'))
    await waitFor(() => expect(notice).toHaveTextContent('certificates.duplicate.notes.keyReplaced {"key":"EC-P384"}'))
    expect(screen.getByLabelText('common.keyAlgorithm')).toHaveValue('RSA')
  })

  it('an HSM key generated on its provider: no word of a local key it never uses', async () => {
    open({ ...SOURCE, uses_hsm: true, hsm_provider_id: 4, hsm_provider_name: 'Token' }, [PARENT], {
      providers: [{ id: 4, name: 'Token', provider_type: 'pkcs11', enabled: true }],
      effective: { allowed_key_types: ['RSA-3072', 'EC-P384'] },
    })
    await waitFor(() => expect(screen.getByLabelText('cas.create.hsmKeyAlgorithm')).toHaveValue('EC-P384'))
    expect(screen.getByTestId('duplicate-ca-note')).not.toHaveTextContent('keyReplaced')
    expect(screen.getByTestId('duplicate-ca-note')).not.toHaveTextContent('hsmAlgorithm')
  })

  it('the digest the parent gives a key that takes none is left to auto', async () => {
    open({ ...SOURCE, key_type: 'ML-DSA-65', hash_algorithm: 'SHA-256', signature_algorithm: 'sha256WithRSAEncryption' })
    fireEvent.change(screen.getByLabelText('common.commonName (CN)'), { target: { value: 'PQ CA 2' } })
    const body = await submitted()
    expect(body.hashAlgorithm).toBe('auto')
  })

  it('the digest follows the parent the operator picks, until the operator picks one', async () => {
    const p384Root = { id: 5, name: 'EC Root', has_private_key: true, status: 'Active', type: 'root', key_type: 'EC-P384' }
    open({ ...SOURCE, key_type: 'EC-P256', hash_algorithm: 'SHA-384' }, [PARENT, p384Root])
    // Under the RSA parent auto gives SHA-256: the source's SHA-384 stays explicit
    expect(screen.getByLabelText('common.signatureAlgorithm')).toHaveValue('sha384')
    fireEvent.change(screen.getByLabelText('cas.parentCA'), { target: { value: '5' } })
    expect(screen.getByLabelText('common.signatureAlgorithm')).toHaveValue('auto')
    fireEvent.change(screen.getByLabelText('common.signatureAlgorithm'), { target: { value: 'sha512' } })
    fireEvent.change(screen.getByLabelText('cas.parentCA'), { target: { value: '3' } })
    expect(screen.getByLabelText('common.signatureAlgorithm')).toHaveValue('sha512')
  })

  it('the auto hint shows the stronger of the key\'s and the parent key\'s digests, as the server signs', async () => {
    const p384Root = { id: 5, name: 'EC Root', has_private_key: true, status: 'Active', type: 'root', key_type: 'EC-P384' }
    open({ ...SOURCE, key_type: 'EC-P256', hash_algorithm: 'SHA-384' }, [PARENT, p384Root])
    fireEvent.change(screen.getByLabelText('cas.parentCA'), { target: { value: '5' } })
    expect(screen.getByLabelText('common.signatureAlgorithm')).toHaveValue('auto')
    expect(screen.getByText('cas.create.digestAutoHint {"digest":"SHA384"}')).toBeTruthy()
  })

  it('a parent picked after the key changed: the digest follows the form\'s key, not the source\'s', async () => {
    const rsaRoot = { ...PARENT, id: 6, name: 'RSA Root', key_type: 'RSA-2048' }
    open({ ...SOURCE, key_type: 'EC-P256', hash_algorithm: 'SHA-384' }, [PARENT, rsaRoot])
    expect(screen.getByLabelText('common.signatureAlgorithm')).toHaveValue('sha384')
    // A P-384 key signs SHA-384 by default under an RSA parent: the source's SHA-384 is auto again
    fireEvent.change(screen.getByLabelText('common.keySize'), { target: { value: 'secp384r1' } })
    expect(screen.getByLabelText('common.keySize')).toHaveValue('secp384r1')
    fireEvent.change(screen.getByLabelText('cas.parentCA'), { target: { value: '6' } })
    expect(screen.getByLabelText('common.signatureAlgorithm')).toHaveValue('auto')
  })

  it('a key that takes no digest under a picker row without key type: auto until a parent gives one', async () => {
    // A picker row (_PICKER_FIELDS) carries no key_type
    const picker = { id: 3, name: 'Example Root', has_private_key: true, status: 'Active', type: 'root' }
    const p384Root = { id: 5, name: 'EC Root', has_private_key: true, status: 'Active', type: 'root', key_type: 'EC-P384' }
    const rsaRoot = { ...PARENT, id: 6, name: 'RSA Root' }
    open({ ...SOURCE, key_type: 'ML-DSA-65', hash_algorithm: 'SHA-384' }, [picker, p384Root, rsaRoot])
    expect(screen.queryByLabelText('common.signatureAlgorithm')).toBeNull()
    fireEvent.change(screen.getByLabelText('cas.parentCA'), { target: { value: '5' } })
    expect(screen.getByLabelText('common.signatureAlgorithm')).toHaveValue('auto')
    fireEvent.change(screen.getByLabelText('cas.parentCA'), { target: { value: '6' } })
    expect(screen.getByLabelText('common.signatureAlgorithm')).toHaveValue('sha384')
  })

  it('a plain creation shows no notice and keeps its defaults', () => {
    mocks.getProviders.mockResolvedValue({ data: [] })
    render(<CreateCAModal open onClose={vi.fn()} cas={[PARENT]} onSuccess={vi.fn()} />)
    expect(screen.queryByTestId('duplicate-ca-note')).toBeNull()
    expect(screen.getByLabelText('common.type')).toHaveValue('root')
    expect(screen.getByLabelText('common.commonName (CN)')).not.toHaveAttribute('data-autofocus')
  })
})
