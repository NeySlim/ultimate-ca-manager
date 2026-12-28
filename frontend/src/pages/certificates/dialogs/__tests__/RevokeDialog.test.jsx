/**
 * Revocation reason dialog (issue #334).
 *
 * Manual revocations used to go through a plain confirm and were recorded as
 * `unspecified`. The dialog now offers the RFC 5280 reason codes, defaults to
 * unspecified, explains the selected code and hands the choice to onConfirm.
 */
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { RevokeDialog as RevokeCertificateModal } from '../RevokeDialog'
import { REVOCATION_REASONS } from '../../../../lib/revocationReasons'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key) => key }),
  initReactI18next: { type: '3rdParty', init: () => {} },
  Trans: ({ children }) => children,
}))
const getAll = vi.hoisted(() => vi.fn())
vi.mock('../../../../services', () => ({ certificatesService: { getById: vi.fn() }, casService: { getAll } }))

const effects = () => [...screen.getByTestId('revoke-effect').querySelectorAll('[data-effect]')].map((e) => e.dataset.effect)

describe('RevokeDialog', () => {
  beforeEach(() => { getAll.mockReset().mockResolvedValue({ data: [
    { refid: 'on', has_private_key: true, cdp_enabled: true, ocsp_enabled: true },
    { refid: 'crl', has_private_key: true, cdp_enabled: true, ocsp_enabled: false },
  ] }) })

  it('says the one effect of the CA that issued it, once that CA is read', async () => {
    render(<RevokeCertificateModal open onClose={() => {}} onConfirm={() => {}}
      certificate={{ name: 'x', caref: 'crl', revocation_published: true, ocsp_answers_revocation: true }} />)
    expect(effects()).toEqual([])
    await waitFor(() => expect(effects()).toEqual(['crl']))
  })

  it('says how many of a selection each effect takes', async () => {
    const items = [{ caref: 'on' }, { caref: 'on' }, { caref: 'on', no_rev_avail: true }, { source: 'msca' }]
      .map((certificate, id) => ({ id, name: `c${id}`, certificate }))
    render(<RevokeCertificateModal open onClose={() => {}} onConfirm={() => {}} items={items} />)
    await waitFor(() => expect(effects()).toEqual(['published', 'shortOcsp', 'microsoft']))
    expect(screen.getAllByText('revocation.effectCount')).toHaveLength(3)
  })

  it('is permanent, but a hold is not', () => {
    render(<RevokeCertificateModal open onClose={() => {}} onConfirm={() => {}} certificate={{ name: 'x' }} />)
    expect(screen.getByTestId('revoke-effect')).toHaveTextContent('revocation.permanent')
    fireEvent.change(screen.getByTestId('revoke-reason'), { target: { value: 'certificateHold' } })
    expect(screen.getByTestId('revoke-effect')).toHaveTextContent('revocation.temporary')
    expect(screen.getByTestId('revoke-effect')).not.toHaveTextContent('revocation.permanent')
  })

  it('offers every RFC 5280 reason, unspecified first and selected', () => {
    render(<RevokeCertificateModal open onClose={() => {}} onConfirm={() => {}} certificate={{ name: 'web.example.com' }} />)
    const select = screen.getByTestId('revoke-reason')
    const values = Array.from(select.querySelectorAll('option')).map(o => o.value)
    expect(values).toEqual(REVOCATION_REASONS)
    expect(values[0]).toBe('unspecified')
    expect(select.value).toBe('unspecified')
    expect(screen.getByText('revocation.hints.unspecified', { exact: false })).toBeInTheDocument()
    expect(screen.getByText('web.example.com')).toBeInTheDocument()
  })

  it('says before the revocation that a compromised key is never certified again', () => {
    render(<RevokeCertificateModal open onClose={() => {}} onConfirm={() => {}} certificate={{ name: 'x' }} />)
    const refused = REVOCATION_REASONS.filter((value) => {
      fireEvent.change(screen.getByTestId('revoke-reason'), { target: { value } })
      return screen.queryByTestId('revoke-key-refused')?.textContent.includes('revocation.neverCertifiedAgain')
    })
    expect(refused).toEqual(['keyCompromise', 'cACompromise'])
  })

  it('hands the chosen reason to onConfirm and shows its hint', () => {
    const onConfirm = vi.fn()
    render(<RevokeCertificateModal open onClose={() => {}} onConfirm={onConfirm} certificate={{ name: 'x' }} />)
    fireEvent.change(screen.getByTestId('revoke-reason'), { target: { value: 'keyCompromise' } })
    expect(screen.getByText('revocation.hints.keyCompromise', { exact: false })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'revocation.confirm' }))
    expect(onConfirm).toHaveBeenCalledWith('keyCompromise')
  })

  it('says the Microsoft CA publishes it only for an AD CS certificate', () => {
    const { rerender } = render(<RevokeCertificateModal open onClose={() => {}} onConfirm={() => {}} certificate={{ name: 'x', source: 'msca' }} />)
    expect(effects()).toEqual(['microsoft'])
    rerender(<RevokeCertificateModal open onClose={() => {}} onConfirm={() => {}} certificate={{ name: 'x', source: 'acme' }} />)
    expect(effects()).not.toContain('microsoft')
  })

  it('resets to unspecified when reopened', () => {
    const { rerender } = render(<RevokeCertificateModal open onClose={() => {}} onConfirm={() => {}} certificate={{ name: 'x' }} />)
    fireEvent.change(screen.getByTestId('revoke-reason'), { target: { value: 'superseded' } })
    rerender(<RevokeCertificateModal open={false} onClose={() => {}} onConfirm={() => {}} certificate={{ name: 'x' }} />)
    rerender(<RevokeCertificateModal open onClose={() => {}} onConfirm={() => {}} certificate={{ name: 'x' }} />)
    expect(screen.getByTestId('revoke-reason').value).toBe('unspecified')
  })

  it('is the mockup dialog: its question, an amber notice, the name, « Motif » and one note', () => {
    render(<RevokeCertificateModal open onClose={() => {}} onConfirm={() => {}} certificate={{ name: 'web.example.com' }} />)
    expect(screen.getByRole('dialog', { name: 'revocation.dialogTitle' })).toHaveClass('narrow')
    expect(screen.getByTestId('revoke-effect')).toHaveClass('notice', 'warn')
    expect(screen.getByLabelText('revocation.reason').closest('label')).toHaveClass('field')
    const note = screen.getByText('revocation.hints.unspecified', { exact: false })
    expect(note).toHaveClass('small', 'muted')
    expect(screen.getByRole('button', { name: 'revocation.confirm' })).toHaveClass('btn', 'danger')
  })

  it('keeps the title and notice a CA revocation passes', () => {
    render(<RevokeCertificateModal open onClose={() => {}} onConfirm={() => {}} certificate={{ name: 'Sub CA' }}
      title="Revoke CA" warning="CA warning" allowHold={false} />)
    expect(screen.getByRole('heading', { name: 'Revoke CA' })).toBeInTheDocument()
    expect(screen.getByText('CA warning', { exact: false }).closest('.notice')).toHaveClass('warn')
    expect(screen.queryByRole('option', { name: 'revocation.reasons.certificateHold' })).toBeNull()
    expect(screen.getByTestId('revoke-effect')).toHaveTextContent('revocation.permanent')
  })

  it('offers under a CA in the CA/Browser Forum mode only the reasons BR 7.2.2 allows a subscriber', () => {
    render(<RevokeCertificateModal open onClose={() => {}} onConfirm={() => {}} certificate={{ name: 'x' }}
      issuer={{ cabf_mode: true, is_root: false }} />)
    const values = Array.from(screen.getByTestId('revoke-reason').querySelectorAll('option')).map(o => o.value)
    expect(values).toEqual(['unspecified', 'keyCompromise', 'affiliationChanged', 'superseded', 'cessationOfOperation',
      'privilegeWithdrawn'])
    expect(screen.getByText('revocation.cabfNote', { exact: false })).toBeInTheDocument()
  })

  it('asks a reason for a CA certificate under a root in the mode, cACompromise offered', () => {
    const onConfirm = vi.fn()
    render(<RevokeCertificateModal open onClose={() => {}} onConfirm={onConfirm} certificate={{ name: 'Sub CA' }}
      caCertificate issuer={{ cabf_mode: true, is_root: true }} />)
    const select = screen.getByTestId('revoke-reason')
    expect(Array.from(select.querySelectorAll('option')).map(o => o.value)).toEqual(['', 'keyCompromise', 'cACompromise',
      'affiliationChanged', 'superseded', 'cessationOfOperation', 'privilegeWithdrawn'])
    const confirm = screen.getByRole('button', { name: 'revocation.confirm' })
    expect(confirm).toBeDisabled()
    fireEvent.change(select, { target: { value: 'cACompromise' } })
    fireEvent.click(confirm)
    expect(onConfirm).toHaveBeenCalledWith('cACompromise')
  })
})
