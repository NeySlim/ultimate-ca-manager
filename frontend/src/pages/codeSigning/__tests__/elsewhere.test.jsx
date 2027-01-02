/** What code signing says elsewhere (#537): a certificate's sheet, its export, its revocation, and the keys of an account. */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor, renderHook } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { enT } from '../../../test/enT'
import { formatDate } from '../../../lib/utils'
import { THUMBPRINT, answers, key, profile, signature, signingCertificate, webCertificate } from './samples'

const m = vi.hoisted(() => ({ getProfiles: vi.fn(), getSignatures: vi.fn(), permissions: [] }))
vi.mock('react-i18next', async () => {
  const { enT: t } = await vi.importActual('../../../test/enT')
  return { useTranslation: () => ({ t, i18n: { language: 'en' } }), initReactI18next: { type: '3rdParty', init: vi.fn() } }
})
vi.mock('../../../services', () => ({
  codeSigningService: { getProfiles: m.getProfiles, getSignatures: m.getSignatures }, certificatesService: {}, casService: { getAll: vi.fn().mockResolvedValue({ data: [] }) },
}))
vi.mock('../../../hooks', () => ({ usePermission: () => ({ hasPermission: (p) => m.permissions.includes(p) }) }))
vi.mock('../../../components/deploy/CertDeploySection', () => ({ CertDeploySection: () => null }))
vi.mock('../../../lib/crossCertificates', () => ({ fetchExportChain: () => Promise.resolve({ gap: null, variants: [] }) }))
vi.mock('../../../lib/exportPassword', () => ({ exportPasswordPolicy: () => ({ min_length: 8, max_length: 64 }), loadExportPasswordPolicy: () => Promise.resolve({ min_length: 8, max_length: 64 }), isExportPasswordValid: () => true }))

import { useCertificateProfiles, useSignedFiles } from '../../../hooks/useCodeSigning'
import { freshDraft } from '../../certificates/issue/issueForm'
import { ISSUE_STATE, ciStep, maySignCode } from '../../../lib/codeSigning'
import ApiKeyList from '../../account/ApiKeyList'
import { ExportDialog } from '../../certificates/dialogs/ExportDialog'
import { RevokeDialog } from '../../certificates/dialogs/RevokeDialog'
import { OverviewPanel } from '../../certificates/inspector/OverviewPanel'

const show = (ui) => render(<MemoryRouter><div className="atl">{ui}</div></MemoryRouter>)
const T = (k, o) => enT(`codeSigning.${k}`, o)
const READ = 'read:code_signing'

beforeEach(() => {
  vi.clearAllMocks()
  m.permissions = [READ]
  m.getProfiles.mockResolvedValue({ data: [profile()] })
  m.getSignatures.mockImplementation(({ page }) => Promise.resolve({ data: [signature({ requested_at: page === 1 ? '2026-12-20T10:00:00Z' : '2026-06-02T10:00:00Z' })], meta: { total: 4, signed: 3, pending: 1 } }))
})

describe('the sheet of a certificate', () => {
  it('names the profile that signs with it and what it signed', async () => {
    show(<OverviewPanel cert={signingCertificate()} title="x" />)
    expect(await screen.findByRole('link', { name: 'Releases' })).toHaveAttribute('href', `/code-signing?item=${answers.profile.id}`)
    expect(await screen.findByRole('link', { name: `${T('signedFiles', { count: 3 })}, ${T('maybeFiles', { count: 1 })}` })).toHaveAttribute('href', `/code-signing?tab=signatures&certificate=${encodeURIComponent(THUMBPRINT)}`)
  })

  it('asks nothing for a certificate without the usage, nor without the permission', () => {
    show(<OverviewPanel cert={webCertificate()} title="x" />)
    m.permissions = []
    show(<OverviewPanel cert={signingCertificate()} title="x" />)
    expect(m.getProfiles).not.toHaveBeenCalled()
    expect(m.getSignatures).not.toHaveBeenCalled()
  })

  it('an earlier version of the certificate in use is held too, another certificate is not', async () => {
    const { result } = renderHook(() => useCertificateProfiles(signingCertificate({ id: 3, refid: 'old', version_of_id: answers.signingCertificate.id }), true))
    await waitFor(() => expect(result.current).toHaveLength(1))
    const other = renderHook(() => useCertificateProfiles(signingCertificate({ id: 4, refid: 'other' }), true))
    await waitFor(() => expect(m.getProfiles).toHaveBeenCalledTimes(2))
    expect(other.result.current).toHaveLength(0)
  })
})

describe('its export and its revocation', () => {
  it('an export says which profile keeps the key, and offers no format with it', () => {
    show(<ExportDialog open onClose={() => {}} onExport={() => {}} hasPrivateKey canExportKey reservedTo="Releases" />)
    expect(screen.getByText(T('exportKept', { name: 'Releases' }))).toBeVisible()
    expect(screen.queryByText('PKCS#12')).toBeNull()
    expect(screen.getByText('PEM')).toBeVisible()
  })

  it('the files signed are counted by the certificate itself, without those only maybe signed, the oldest line giving the date', async () => {
    const { result } = renderHook(() => useSignedFiles(signingCertificate(), true))
    await waitFor(() => expect(result.current).toEqual({ signed: 3, maybe: 1, since: '2026-06-02T10:00:00Z' }))
    expect(m.getSignatures.mock.calls.map(([q]) => q)).toEqual([{ certificate: THUMBPRINT, page: 1, per_page: 1 }, { certificate: THUMBPRINT, page: 4, per_page: 1 }])
  })

  it('the revocation says how many files it reaches, and nothing at zero', () => {
    const dialog = (signedFiles) => show(<RevokeDialog open onClose={() => {}} onConfirm={() => {}} certificate={signingCertificate()} signedFiles={signedFiles} />)
    const { unmount } = dialog({ signed: 3, maybe: 1, since: '2026-06-02T10:00:00Z' })
    expect(screen.getByTestId('revoke-signed-files')).toHaveTextContent(`Since ${formatDate('2026-06-02T10:00:00Z')}: 3 files signed, 1 maybe.`)
    unmount()
    const onlyMaybe = dialog({ signed: 0, maybe: 2, since: '2026-06-02T10:00:00Z' })
    expect(screen.getByTestId('revoke-signed-files')).toHaveTextContent(`Since ${formatDate('2026-06-02T10:00:00Z')}: 2 files maybe signed.`)
    onlyMaybe.unmount()
    dialog({ signed: 0, maybe: 0 })
    expect(screen.queryByTestId('revoke-signed-files')).toBeNull()
  })
})

describe('the keys of an account', () => {
  const row = answers.accountKey
  const list = (profiles) => show(<ApiKeyList keys={[row]} profiles={profiles} loading={false} onRevoke={() => {}} onDelete={() => {}} onCopy={() => {}} />)

  it('a bound key links to its profile', () => {
    list([profile({ keys: [key()] })])
    expect(screen.getAllByRole('link', { name: 'Releases' })[0]).toHaveAttribute('href', `/code-signing?item=${answers.profile.id}`)
  })

  it('without its profile it still says what it is for', () => {
    list([])
    expect(screen.queryByRole('link')).toBeNull()
    expect(screen.getAllByText(enT('common.codeSigning'))[0]).toBeVisible()
  })
})

describe('the rules shared', () => {
  it('a certificate may sign with the usage, a key held and an accepted algorithm', () => {
    expect(maySignCode(signingCertificate())).toBe(true)
    for (const key_type of ['RSA 2048', 'RSA 4096', 'EC secp384r1', 'EC secp521r1']) expect(maySignCode(signingCertificate({ key_type })), key_type).toBe(true)
    for (const extra of [{ key_type: 'EC secp256k1' }, { key_type: 'EC brainpoolP256r1' }, { key_type: 'RSA 1024' }, { key_type: 'RSA 8192' }, { key_type: 'ML-DSA-65' }, { key_type: 'Ed25519' }, { revoked: true }, { archived: true }, { has_private_key: false }, { pem: null }]) {
      expect(maySignCode(signingCertificate(extra)), JSON.stringify(extra)).toBe(false)
    }
    expect(maySignCode(webCertificate())).toBe(false)
  })

  it('the issue form opens on code signing with an RSA 3072 key', () => {
    expect(freshDraft(ISSUE_STATE.prefill)).toMatchObject({ key: 'RSA-3072', keyBy: 'user', cert_type: 'code_signing' })
  })

  it('the step of the CI survives the quotes of a profile name', () => {
    expect(ciStep({ origin: 'https://ucm.example.com', profile: `Bob's "x"` })).toContain(`{profile: "Bob'\\''s \\"x\\"", request`)
    expect(ciStep({ origin: 'https://ucm.example.com', profile: 'x', algorithm: 'sha384', fileType: 'msi' })).toMatch(/-h sha384 -in setup\.msi[\s\S]*setup-signed\.msi$/)
  })
})
