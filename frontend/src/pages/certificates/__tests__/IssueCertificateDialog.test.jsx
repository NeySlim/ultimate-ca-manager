/**
 * The issue dialog: its title follows the step, an issuance ends on a result screen that opens
 * the certificate on demand, a request held for approval says so and links to it, a CSR is
 * uploaded once and signed.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { act, cleanup, render, screen, fireEvent, waitFor, within } from '@testing-library/react'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router'
import { LABEL, P, choose, reviewAndIssue, toReview, type } from './issueFormTestUtils'
import {
  IP_FIRST_CSR, IP_FIRST_DECODED, ISSUE_462_CN, ISSUE_462_CSR, ISSUE_462_DECODED, NO_SUBJECT_CSR, NO_SUBJECT_DECODED, NO_SUBJECT_DNS,
} from '../../../test/issue462Csr'
import { apiContract } from '../../../test/apiContract'

const mocks = vi.hoisted(() => ({
  create: vi.fn(), renew: vi.fn(), upload: vi.fn(), sign: vi.fn(), decodeCsr: vi.fn(), previewSans: vi.fn(),
  notify: { showSuccess: vi.fn(), showWarning: vi.fn(), showError: vi.fn(), showConfirm: vi.fn() },
  scopes: [],
}))

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key, o) => (o?.policy ? `${key}:${o.policy}` : key) }),
}))
vi.mock('../../../contexts', () => ({ useNotification: () => mocks.notify }))
vi.mock('../../../hooks', () => ({ usePermission: () => ({ hasPermission: (s) => mocks.scopes.includes(s) }) }))
const result = () => screen.getByTestId('issue-result')
const button = (name) => screen.getByRole('button', { name })
vi.mock('../../../services', () => ({
  certificatesService: { create: mocks.create, renew: mocks.renew },
  csrsService: { upload: mocks.upload, sign: mocks.sign, previewSans: mocks.previewSans },
  casService: { getAll: vi.fn().mockResolvedValue({ data: [] }) },
  templatesService: { getAll: vi.fn().mockResolvedValue({ data: [] }), getForCA: vi.fn().mockResolvedValue({ data: [] }) },
  ekuService: { getKnown: vi.fn().mockResolvedValue({ data: { ekus: [] } }) },
  policiesService: { getEffective: vi.fn().mockResolvedValue({ data: { allowed_key_types: null } }) },
  toolsService: { decodeCsr: mocks.decodeCsr },
}))

vi.mock('../dialogs/CertificateDownload', () => ({
  CertificateDownload: ({ certificate, onClose }) => <div data-testid="download-stub">{certificate.id}<button type="button" onClick={onClose}>close-download</button></div>,
}))
vi.mock('../../../components/deploy/DeployWizard', () => ({ default: ({ certificate }) => <div data-testid="deploy-stub">{certificate.id}</div> }))

import { IssueCertificateDialog } from '../IssueCertificateDialog'
import { casService } from '../../../services'

const casGetAll = casService.getAll

const CAS = [{ id: 3, descr: 'Services CA', has_private_key: true }]
const heading = () => screen.getByRole('heading', { level: 2 }).textContent

function Where() { const l = useLocation(); return <p data-testid="where">{l.pathname + l.search}</p> }

function renderDialog(props = {}) {
  const onOpenChange = vi.fn()
  const onIssued = vi.fn()
  const onOpen = vi.fn()
  render(
    <MemoryRouter initialEntries={['/certificates']}>
      <Routes><Route path="*" element={<Where />} /></Routes>
      <IssueCertificateDialog open onOpenChange={onOpenChange} cas={CAS} onIssued={onIssued} onOpen={onOpen} {...props} />
    </MemoryRouter>,
  )
  return { onOpenChange, onIssued, onOpen }
}

describe('IssueCertificateDialog', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mocks.scopes = []
    mocks.previewSans.mockResolvedValue({ data: apiContract('csrs_preview_sans') })
  })

  it('names the step in its title, ends on a result screen and opens the certificate on demand', async () => {
    mocks.create.mockResolvedValue({ data: { id: 41, cn: 'service.example.com' } })
    const { onOpenChange, onIssued, onOpen } = renderDialog()
    expect(heading()).toBe(`${P}titleIssue`)
    type(LABEL.cn, 'service.example.com')
    fireEvent.click(screen.getByRole('button', { name: new RegExp(`${P}toReview`) }))
    await screen.findByTestId('issue-review')
    expect(heading()).toBe(`${P}titleReview`)
    // The Review step gives the focus to the close button, as the Atelier does
    await waitFor(() => expect(document.activeElement).toBe(button("common.closeWindow")))
    fireEvent.click(screen.getByTestId('issue-submit'))
    await screen.findByTestId('issue-result')
    expect(mocks.create.mock.calls[0][0]).toMatchObject({ ca_id: '3', cn: 'service.example.com' })
    // The list reloads at once; the dialog stays on its result, without a toast
    expect(onIssued).toHaveBeenCalledWith({ id: 41, cn: 'service.example.com' })
    expect(onOpenChange).not.toHaveBeenCalled()
    expect(mocks.notify.showSuccess).not.toHaveBeenCalled()
    expect(heading()).toBe(`${P}result.issued.head`)
    expect(result().textContent).toContain(`${P}result.issued.title`)
    expect(button('common.close')).toBeTruthy()
    fireEvent.click(button(`${P}resultViewCertificate`))
    expect(onOpenChange).toHaveBeenCalledWith(false)
    expect(onOpen).toHaveBeenCalledWith({ id: 41, cn: 'service.example.com' })
  })

  it('says when a policy holds the request for approval and links to the request', async () => {
    mocks.scopes = ['read:approvals']
    mocks.create.mockResolvedValue({ data: { approval_required: true, approval_id: 7, policy_name: 'Four eyes' } })
    const { onOpenChange, onIssued } = renderDialog()
    type(LABEL.cn, 'service.example.com')
    fireEvent.click(screen.getByRole('button', { name: new RegExp(`${P}toReview`) }))
    fireEvent.click(await screen.findByTestId('issue-submit'))
    await screen.findByTestId('issue-result')
    expect(heading()).toBe(`${P}result.approval.head`)
    expect(result().textContent).toContain(`${P}result.approval.copy:Four eyes`)
    expect(screen.queryByRole('button', { name: `${P}resultViewCertificate` })).toBeNull()
    expect(onIssued).not.toHaveBeenCalled()
    fireEvent.click(button(`${P}resultViewApproval`))
    expect(onOpenChange).toHaveBeenCalledWith(false)
    expect(screen.getByTestId('where').textContent).toBe('/approvals?id=7')
  })

  it('offers no link to the request to an operator who may not read approvals', async () => {
    mocks.create.mockResolvedValue({ data: { approval_required: true, approval_id: 7, policy_name: 'Four eyes' } })
    renderDialog()
    type(LABEL.cn, 'service.example.com')
    fireEvent.click(screen.getByRole('button', { name: new RegExp(`${P}toReview`) }))
    fireEvent.click(await screen.findByTestId('issue-submit'))
    await screen.findByTestId('issue-result')
    expect(screen.queryByRole('button', { name: `${P}resultViewApproval` })).toBeNull()
    expect(button('common.close')).toBeTruthy()
  })

  it('uploads a CSR once and signs it, also when a refused signature is tried again', async () => {
    mocks.scopes = ['write:csrs']
    // The shape decode-csr answers: a subject dict, the key described apart
    mocks.decodeCsr.mockResolvedValue({ data: { subject: { commonName: 'device.example.com' }, public_key: { type: 'RSA', size: 2048 }, extensions: {} } })
    mocks.upload.mockResolvedValue({ data: { id: 55 } })
    mocks.sign.mockRejectedValueOnce(new Error('Policy refuses RSA-1024')).mockResolvedValueOnce({ data: { id: 56 } })
    const { onIssued } = renderDialog()
    choose(LABEL.ca, '3')
    fireEvent.click(screen.getByLabelText(new RegExp(`${P}keyCsr`)))
    type(`${P}csr`, '-----BEGIN CERTIFICATE REQUEST-----\nMIIB\n-----END CERTIFICATE REQUEST-----')
    fireEvent.click(screen.getByRole('button', { name: new RegExp(`${P}toReview`) }))
    fireEvent.click(await screen.findByTestId('issue-submit'))
    expect((await screen.findByRole('alert')).textContent).toContain('Policy refuses RSA-1024')
    fireEvent.click(screen.getByTestId('issue-submit'))
    await waitFor(() => expect(onIssued).toHaveBeenCalledWith({ id: 56 }))
    await screen.findByTestId('issue-result')
    expect(mocks.upload).toHaveBeenCalledTimes(1)
    expect(mocks.sign).toHaveBeenCalledTimes(2)
    expect(mocks.sign.mock.calls[1].slice(0, 4)).toEqual([55, '3', 365, 'server'])
  })

  it('signs a CSR for a duration in hours in seconds (#477)', async () => {
    mocks.scopes = ['write:csrs']
    mocks.decodeCsr.mockResolvedValue({ data: { subject: { commonName: 'device.example.com' }, public_key: { type: 'RSA', size: 2048 }, extensions: {} } })
    mocks.upload.mockResolvedValue({ data: { id: 55 } })
    mocks.sign.mockResolvedValue({ data: { id: 57 } })
    const { onIssued } = renderDialog()
    choose(LABEL.ca, '3')
    fireEvent.click(screen.getByLabelText(new RegExp(`${P}keyCsr`)))
    type(`${P}csr`, '-----BEGIN CERTIFICATE REQUEST-----\nMIIB\n-----END CERTIFICATE REQUEST-----')
    choose('common.duration.unit', 'hours')
    type(LABEL.days, '6')
    fireEvent.click(screen.getByRole('button', { name: new RegExp(`${P}toReview`) }))
    fireEvent.click(await screen.findByTestId('issue-submit'))
    await waitFor(() => expect(onIssued).toHaveBeenCalledWith({ id: 57 }))
    expect(mocks.sign.mock.calls[0].slice(0, 4)).toEqual([55, '3', { validity_seconds: 21600 }, 'server'])
    expect(mocks.sign.mock.calls[0][6]).not.toHaveProperty('validity_seconds')
  })

  // POST /csrs/preview-sans, its names changed to the case's
  const previewOf = (sans) => ({ data: { ...apiContract('csrs_preview_sans'), sans } })

  describe('reads the CSR as decode-csr describes it (#462)', () => {
    const review = async (decoded, pem = ISSUE_462_CSR, issued = decoded?.extensions?.subject_alt_names || []) => {
      mocks.scopes = ['write:csrs']
      mocks.decodeCsr.mockResolvedValue({ data: decoded })
      mocks.previewSans.mockResolvedValue(previewOf(issued))
      renderDialog()
      choose(LABEL.ca, '3')
      fireEvent.click(screen.getByLabelText(new RegExp(`${P}keyCsr`)))
      type(`${P}csr`, pem)
      return toReview()
    }

    it('names the review after the CN of the HPE iLO CSR and its key, then signs it', async () => {
      mocks.upload.mockResolvedValue({ data: { id: 55 } })
      mocks.sign.mockResolvedValue({ data: { id: 56 } })
      const step = await review(ISSUE_462_DECODED)
      expect(mocks.decodeCsr).toHaveBeenCalledWith({ pem: ISSUE_462_CSR.trim() })
      expect(screen.queryByText(new RegExp(`${P}csrUnreadable`))).toBeNull()
      expect(within(step).getByRole('heading').textContent).toBe(ISSUE_462_CN)
      expect(step.querySelector('[data-row="key"] dd').textContent).toBe('RSA 2048')
      expect(step.textContent).not.toContain('[object Object]')
      fireEvent.click(screen.getByTestId('issue-submit'))
      await screen.findByTestId('issue-result')
      expect(mocks.upload.mock.calls[0][0]).toContain('BEGIN CERTIFICATE REQUEST')
      expect(mocks.sign).toHaveBeenCalledTimes(1)
    })

    // The lines of the review's SAN row, one per name
    const sanLines = (step) => [...step.querySelector('[data-row="sans"] dd').childNodes].map((n) => n.textContent).filter(Boolean)

    it('lists the names the CSR of #462 asks for, which its certificate keeps', async () => {
      const step = await review(ISSUE_462_DECODED)
      expect(sanLines(step)).toEqual([`DNS : ${ISSUE_462_CN}`])
    })

    it('lists the names preview-sans answers for the CSR and the names added in the dialog', async () => {
      mocks.scopes = ['write:csrs']
      mocks.decodeCsr.mockResolvedValue({ data: ISSUE_462_DECODED })
      mocks.previewSans.mockResolvedValue(previewOf([`DNS:${ISSUE_462_CN}`, 'DNS:extra.home.arpa']))
      renderDialog()
      choose(LABEL.ca, '3')
      fireEvent.click(screen.getByLabelText(new RegExp(`${P}keyCsr`)))
      type(`${P}csr`, ISSUE_462_CSR)
      fireEvent.change(screen.getAllByLabelText(new RegExp(`${P}sanValue`))[0], { target: { value: 'extra.home.arpa' } })
      fireEvent.click(screen.getByRole('button', { name: `${P}addSan` }))
      fireEvent.change(screen.getAllByLabelText(new RegExp(`${P}sanValue`))[1], { target: { value: ISSUE_462_CN } })
      const step = await toReview()
      expect(mocks.previewSans).toHaveBeenCalledWith(ISSUE_462_CSR.trim(), expect.objectContaining({
        cert_type: 'server', san_dns: ['extra.home.arpa', ISSUE_462_CN],
      }))
      expect(sanLines(step)).toEqual([`DNS : ${ISSUE_462_CN}`, 'DNS : extra.home.arpa'])
    })

    it('lists the names a CSR without SAN gets from its CN, as the server answers them', async () => {
      const step = await review({ subject: { commonName: 'www.example.com' }, public_key: { type: 'RSA', size: 2048 }, extensions: {} },
        ISSUE_462_CSR, ['DNS:www.example.com'])
      expect(sanLines(step)).toEqual(['DNS : www.example.com'])
    })

    it('shows the answer of preview-sans as the server gives it', async () => {
      const step = await review({ subject: { commonName: 'contract.preview.example' }, public_key: { type: 'RSA', size: 2048 }, extensions: {} },
        ISSUE_462_CSR, apiContract('csrs_preview_sans').sans)
      expect(sanLines(step)).toEqual(['DNS : contract.preview.example', 'Email : ops@preview.example', 'IP : 192.0.2.10'])
    })

    it('keeps the form on the CSR with the reason when the signature would refuse its names', async () => {
      mocks.scopes = ['write:csrs']
      mocks.decodeCsr.mockResolvedValue({ data: ISSUE_462_DECODED })
      mocks.previewSans.mockRejectedValue(new Error("Invalid DNS name(s) in the request: 'bad_name.example'"))
      renderDialog()
      choose(LABEL.ca, '3')
      fireEvent.click(screen.getByLabelText(new RegExp(`${P}keyCsr`)))
      type(`${P}csr`, ISSUE_462_CSR)
      fireEvent.click(screen.getByRole('button', { name: new RegExp(`${P}toReview`) }))
      expect(await screen.findByText("Invalid DNS name(s) in the request: 'bad_name.example'")).toBeTruthy()
      expect(screen.queryByTestId('issue-review')).toBeNull()
    })

    it('lists every type of name decode-csr reads, in its order', async () => {
      const names = ['DNS:tool.example.com', 'IP:2001:db8::1', 'Email:ops@example.com', 'URI:https://tool.example.com/', 'UPN:ops@example.com']
      const step = await review({ ...ISSUE_462_DECODED, extensions: { subject_alt_names: names } })
      expect(sanLines(step)).toEqual([
        'DNS : tool.example.com', 'IP : 2001:db8::1', 'Email : ops@example.com', 'URI : https://tool.example.com/', 'UPN : ops@example.com',
      ])
    })

    it('names a CSR without subject after its first DNS name', async () => {
      const step = await review(NO_SUBJECT_DECODED, NO_SUBJECT_CSR)
      expect(within(step).getByRole('heading').textContent).toBe(NO_SUBJECT_DNS)
      expect(step.querySelector('[data-row="key"] dd').textContent).toBe('ECDSA P-256')
    })

    it('names a CSR without subject as its signature will: the first DNS or IP name of at most 64 characters', async () => {
      let step = await review(IP_FIRST_DECODED, IP_FIRST_CSR)
      expect(within(step).getByRole('heading').textContent).toBe('192.0.2.1')
      cleanup()
      const long = `${'a'.repeat(53)}.example.com`
      step = await review({ ...NO_SUBJECT_DECODED, extensions: { subject_alt_names: [`DNS:${long}`, 'DNS:short.example'] } })
      expect(within(step).getByRole('heading').textContent).toBe('short.example')
      cleanup()
      // None fits a CN: the certificate list names it after its first DNS name
      step = await review({ ...NO_SUBJECT_DECODED, extensions: { subject_alt_names: [`DNS:${long}`] } })
      expect(within(step).getByRole('heading').textContent).toBe(long)
    })

    it('names a CSR whose subject has no CN after its subject, then a dash when nothing names it', async () => {
      let step = await review({ subject: { organizationName: 'Example', countryName: 'FR' }, public_key: { type: 'RSA', size: 3072 }, extensions: {} })
      expect(within(step).getByRole('heading').textContent).toBe('O=Example, C=FR')
      cleanup()
      step = await review({ subject: {}, public_key: { type: 'RSA', size: 2048 }, extensions: {} })
      expect(within(step).getByRole('heading').textContent).toBe('—')
    })
  })

  const renewNow = () => fireEvent.click(screen.getByTestId('issue-submit'))

  it('renews on one screen: the title names the certificate and only the duration travels', async () => {
    mocks.renew.mockResolvedValue({ data: { id: 12 } })
    const certificate = { id: 12, cn: 'old.example.com', valid_from: '2026-01-01T00:00:00Z', valid_to: '2026-04-01T00:00:00Z' }
    const { onIssued } = renderDialog({ mode: 'renew', certificate, cas: undefined })
    expect(heading()).toBe(`${P}titleRenew`)
    type(LABEL.days, '30')
    renewNow()
    await waitFor(() => expect(mocks.renew).toHaveBeenCalledWith(12, { validity_days: 30 }))
    await waitFor(() => expect(onIssued).toHaveBeenCalled())
    await screen.findByTestId('issue-result')
    expect(heading()).toBe(`${P}result.renewed.head`)
    expect(screen.queryByTestId('result-previous')).toBeNull()
  })

  it('says once renewed what becomes of the previous version', async () => {
    mocks.renew.mockResolvedValue({ data: { id: 12, previous_version: { id: 13, valid_to: '2099-04-01T00:00:00Z', old_certificate_policy: 'keep' } } })
    renderDialog({ mode: 'renew', certificate: { id: 12, cn: 'old.example.com', valid_from: '2026-01-01T00:00:00Z', valid_to: '2099-04-01T00:00:00Z' }, cas: undefined })
    renewNow()
    expect(await screen.findByTestId('result-previous')).toHaveTextContent('previousVersions.result')
  })

  it('renews a certificate longer than the bound of a typed duration when its duration is left as is', async () => {
    mocks.renew.mockResolvedValue({ data: { id: 12 } })
    // 3 969 days: the server keeps an original duration it would refuse as a typed one
    const certificate = { id: 12, cn: 'ad.example.com', valid_from: '2016-01-01T00:00:00Z', valid_to: '2026-11-13T00:00:00Z' }
    renderDialog({ mode: 'renew', certificate, cas: undefined })
    expect(screen.getByLabelText(LABEL.days).value).toBe('3969')
    renewNow()
    await waitFor(() => expect(mocks.renew).toHaveBeenCalledWith(12, {}))
  })

  it('refuses a typed renewal duration ending past 9999 (#497)', async () => {
    const certificate = { id: 12, cn: 'ad.example.com', valid_from: '2016-01-01T00:00:00Z', valid_to: '2026-11-13T00:00:00Z' }
    renderDialog({ mode: 'renew', certificate, cas: undefined })
    type(LABEL.days, '10000000')
    renewNow()
    expect(await screen.findByText('common.duration.pastEnd')).toBeTruthy()
    expect(mocks.renew).not.toHaveBeenCalled()
  })

  it('offers Download and Deploy beside View once issued, and comes back to them', async () => {
    mocks.scopes = ['write:deploy']
    mocks.create.mockResolvedValue({ data: { id: 41, cn: 'service.example.com', pem: 'PEM', valid_to: '2099-01-01T00:00:00Z' } })
    renderDialog()
    choose(LABEL.ca, '3')
    type(LABEL.cn, 'service.example.com')
    await reviewAndIssue(mocks.create)
    await screen.findByTestId('issue-result')
    expect(within(result()).getAllByRole('button').map((b) => b.textContent)).toEqual([
      'common.close', `${P}resultDeploy`, 'common.download', `${P}resultViewCertificate`])
    const download = button('common.download')
    download.focus()
    fireEvent.click(download)
    expect(screen.getByTestId('download-stub')).toHaveTextContent('41')
    fireEvent.click(button('close-download'))
    expect(screen.queryByTestId('download-stub')).toBeNull()
    fireEvent.click(button(`${P}resultDeploy`))
    expect(await screen.findByTestId('deploy-stub')).toHaveTextContent('41')
    expect(result()).toBeInTheDocument()
  })

  it('offers no Deploy without the right to it', async () => {
    mocks.create.mockResolvedValue({ data: { id: 41, cn: 'service.example.com', pem: 'PEM' } })
    renderDialog()
    choose(LABEL.ca, '3')
    type(LABEL.cn, 'service.example.com')
    await reviewAndIssue(mocks.create)
    await screen.findByTestId('issue-result')
    expect(screen.queryByRole('button', { name: `${P}resultDeploy` })).toBeNull()
  })

  it.each([
    ['who may create one goes to the assistant', ['write:cas'], 'text', '/cas?action=setup-pki'],
    ['who may not is told whom to ask', [], 'ask', null],
  ])('without an authority that signs, no form: %s', async (_, scopes, text, to) => {
    mocks.scopes = ['read:cas', ...scopes]
    const { onOpenChange } = renderDialog({ cas: [{ id: 9, descr: 'Offline root' }] })
    expect(screen.queryByLabelText(LABEL.cn)).toBeNull()
    expect(screen.getByText(`${P}noAuthority.${text}`)).toBeInTheDocument()
    const go = screen.queryByRole('button', { name: 'cas.pkiWizard.open' })
    if (!to) { expect(go).toBeNull(); return }
    fireEvent.click(go)
    expect(onOpenChange).toHaveBeenCalledWith(false)
    expect(screen.getByTestId('where')).toHaveTextContent(to)
  })

  it('a list of authorities that could not be read is not « none »', async () => {
    casGetAll.mockRejectedValueOnce(new Error('down'))
    renderDialog({ cas: undefined })
    await act(async () => {})
    expect(screen.getByLabelText(LABEL.cn)).toBeInTheDocument()
    expect(screen.queryByText(/noAuthority/)).toBeNull()
  })

  it('does not close while the request is out: Escape and the close button wait for the answer', async () => {
    let answer
    mocks.create.mockReturnValue(new Promise((resolve) => { answer = resolve }))
    const { onOpenChange } = renderDialog()
    type(LABEL.cn, 'service.example.com')
    fireEvent.click(screen.getByRole('button', { name: new RegExp(`${P}toReview`) }))
    fireEvent.click(await screen.findByTestId('issue-submit'))
    await waitFor(() => expect(mocks.create).toHaveBeenCalled())
    fireEvent.keyDown(document.activeElement || document.body, { key: 'Escape' })
    fireEvent.click(button("common.closeWindow"))
    expect(onOpenChange).not.toHaveBeenCalled()
    answer({ data: { id: 41, cn: 'service.example.com' } })
    await screen.findByTestId('issue-result')
    // Once the answer is shown, Escape closes again
    fireEvent.keyDown(document.activeElement || document.body, { key: 'Escape' })
    expect(onOpenChange).toHaveBeenCalledWith(false)
  })
})
