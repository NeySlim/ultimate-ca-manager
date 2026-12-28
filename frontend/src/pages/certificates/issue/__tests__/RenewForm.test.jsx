/** The renewal on one screen: before and after, the duration alone to enter, the rest folded, the refusal in place. */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, fireEvent, waitFor, within, act } from '@testing-library/react'
import { RenewForm } from '../RenewForm'
import { formatDate } from '../../../../lib/utils'
import { LABEL, P, choose, field, type } from '../../__tests__/issueFormTestUtils'

const R = 'certificates.renewForm.'
const t = (key, o) => (o && ['key', 'name', 'duration', 'date', 'parent'].some((k) => k in o) ? `${key}:${JSON.stringify(o)}` : key)
const CERT = {
  id: 12, cn: 'web.example.com', caref: 'svc', issuer_name: 'Services CA', key_type: 'RSA 2048', signature_algorithm: 'SHA256-RSA',
  template_name: 'TLS', descr: 'Front', organization: 'Example', ocsp_must_staple: true,
  valid_from: '2026-01-01T00:00:00Z', valid_to: '2026-04-01T00:00:00Z', san_dns: '["web.example.com"]', san_ip: '["192.0.2.1"]',
  extensions: {
    extended_key_usage: { usages: [{ name: 'serverAuth', oid: '1.3.6.1.5.5.7.3.1' }] },
    other_extensions: [{ oid: '1.3.6.1.4.1.32473.1', critical: true, value_hex: '0c0161' }],
  },
}
const CAS = [{ id: 1, refid: 'root', descr: 'Root CA' }, { id: 3, refid: 'svc', descr: 'Services CA', parent_id: 1 }]

const day = (iso) => formatDate(iso, { time: false })

const show = (props = {}) => {
  const onSubmit = props.onSubmit || vi.fn().mockResolvedValue({ result: {} })
  const onSent = vi.fn()
  render(<RenewForm certificate={CERT} cas={CAS} onSent={onSent} onCancel={() => {}} t={t} {...props} onSubmit={onSubmit} />)
  return { onSubmit, onSent }
}
const cells = (id) => [...document.querySelector(`tr[data-row="${id}"]`).querySelectorAll('td')].map((c) => c.textContent)
const submit = () => fireEvent.click(screen.getByTestId('issue-submit'))

describe('RenewForm', () => {
  beforeEach(() => { vi.useFakeTimers({ now: new Date('2026-03-25T12:00:00Z'), toFake: ['Date'] }) })
  afterEach(() => vi.useRealTimers())

  it('puts the end and the key side by side, now and once renewed, and has one entry', async () => {
    const { onSubmit, onSent } = show()
    expect(cells('expiry')).toEqual([day('2026-04-01T00:00:00Z'), day('2026-06-23T12:00:00Z')])
    expect(cells('key')).toEqual(['RSA 2048', `${R}newKey:{"key":"RSA 2048"}`])
    expect(field(LABEL.days)).toHaveValue('90')
    expect(screen.getAllByRole('textbox')).toHaveLength(1)
    submit()
    await waitFor(() => expect(onSent).toHaveBeenCalledWith({ result: {} }))
    // The duration as it was is not sent: the server keeps it to the second
    expect(onSubmit).toHaveBeenCalledWith({}, { kind: 'renew' })
  })

  it('moves the end with the duration, says what it was and sends it', async () => {
    const { onSubmit } = show()
    type(LABEL.days, '30')
    expect(cells('expiry')[1]).toBe(day('2026-04-24T12:00:00Z'))
    expect(screen.getByText(new RegExp(`^${R}was`))).toBeInTheDocument()
    submit()
    await waitFor(() => expect(onSubmit).toHaveBeenCalledWith({ validity_days: 30 }, { kind: 'renew' }))
  })

  it('warns when the renewed certificate would not last longer, or its authority cuts it', () => {
    show({ cas: [CAS[0], { ...CAS[1], valid_to: '2026-05-01T00:00:00Z' }] })
    expect(screen.getByTestId('renew-capped')).toBeInTheDocument()
    expect(cells('expiry')[1]).toBe(day('2026-05-01T00:00:00Z'))
    type(LABEL.days, '2')
    expect(screen.queryByTestId('renew-capped')).toBeNull()
    expect(screen.getByTestId('renew-no-gain')).toBeInTheDocument()
    // The day the current one ends is no gain either, a few hours after it or not
    type(LABEL.days, '7')
    expect(cells('expiry')[1]).toBe(cells('expiry')[0])
    expect(screen.getByTestId('renew-no-gain')).toBeInTheDocument()
    type(LABEL.days, '30')
    expect(screen.queryByTestId('renew-no-gain')).toBeNull()
  })

  it('keeps an hour for an hour, in its unit, and sends another duration in seconds', async () => {
    // Issued at 12:00 for an hour: notBefore backdated 15 minutes
    const certificate = { id: 12, cn: 'short.example.com', valid_from: '2026-12-06T11:45:00Z', valid_to: '2026-12-06T13:00:00Z' }
    const { onSubmit } = show({ certificate })
    expect(field(LABEL.days)).toHaveValue('1')
    expect(field('common.duration.unit')).toHaveValue('hours')
    type(LABEL.days, '2')
    submit()
    await waitFor(() => expect(onSubmit).toHaveBeenCalledWith({ validity_seconds: 7200 }, { kind: 'renew' }))
  })

  it('refuses under 60 seconds in place, without a request', () => {
    const { onSubmit } = show()
    choose('common.duration.unit', 'seconds')
    type(LABEL.days, '59')
    submit()
    expect(screen.getByText('common.duration.tooShort')).toBeInTheDocument()
    expect(field(LABEL.days)).toHaveAttribute('aria-invalid', 'true')
    expect(onSubmit).not.toHaveBeenCalled()
  })

  it('a certificate without expiry is renewed without one', () => {
    show({ certificate: { ...CERT, valid_to: '9999-12-31T23:59:59Z' } })
    expect(cells('expiry')).toEqual(['common.noExpiry', 'common.noExpiry'])
    expect(field(LABEL.days)).toHaveValue('')
  })

  it('folds what does not change, each fact in it', () => {
    show()
    const toggle = screen.getByRole('button', { name: new RegExp(`${R}kept`) })
    const panel = document.getElementById(toggle.getAttribute('aria-controls'))
    expect(panel).not.toBeVisible()
    fireEvent.click(toggle)
    expect(toggle).toHaveAttribute('aria-expanded', 'true')
    expect(panel).toBeVisible()
    for (const text of ['Services CA', 'TLS', 'DNS : web.example.com', 'IP : 192.0.2.1', `${P}eku.serverAuth`, 'SHA-256',
      'certificates.ocspMustStaple', '1.3.6.1.4.1.32473.1 = 0c0161', 'Front']) expect(within(panel).getByText(text, { exact: false })).toBeInTheDocument()
  })

  it('says beforehand that a CA in the CA/Browser Forum mode refuses it', () => {
    show({ cas: [CAS[0], { ...CAS[1], cabf_mode: true }] })
    expect(screen.getByTestId('issue-cabf-renew')).toHaveTextContent(`${P}renewCabfNotice`)
  })

  it('shows a refusal in place, keeps the entry, and a double click sends once', async () => {
    let refuse
    const onSubmit = vi.fn(() => new Promise((_, reject) => { refuse = reject }))
    const { onSent } = show({ onSubmit })
    submit()
    submit()
    await act(async () => refuse(new Error('Policy caps it')))
    expect(onSubmit).toHaveBeenCalledTimes(1)
    expect(screen.getByRole('alert')).toHaveTextContent('Policy caps it')
    expect(field(LABEL.days)).toHaveValue('90')
    expect(onSent).not.toHaveBeenCalled()
  })

  describe('the old certificate', () => {
    const withDefault = (deployment, more) => ({ ...CERT, old_certificate_default: { old_certificate: 'after_deployment', deployment, ...more } })
    const said = () => screen.getByTestId('old-certificate-effect').textContent
    const pick = (value) => fireEvent.change(field('previousVersions.choice.label'), { target: { value } })

    it('says what becomes of it before the choice, and sends what it said', async () => {
      const { onSubmit } = show({ certificate: withDefault('no_deployment') })
      // Nothing can prove the new one is in use: the choice says what the sentence says
      expect(field('previousVersions.choice.label')).toHaveValue('keep')
      expect(said()).toMatch(/^previousVersions\.effect\.keep/)
      submit()
      await waitFor(() => expect(onSubmit).toHaveBeenCalledWith({ old_certificate: 'keep' }, { kind: 'renew' }))
      pick('now')
      expect(said()).toMatch(/^previousVersions\.effect\.now/)
      submit()
      await waitFor(() => expect(onSubmit).toHaveBeenLastCalledWith({ old_certificate: 'now' }, { kind: 'renew' }))
    })

    it('waits for the deployments that can prove it, a paused one included', async () => {
      const { onSubmit } = show({ certificate: withDefault('paused') })
      expect(field('previousVersions.choice.label')).toHaveValue('after_deployment')
      expect(said()).toMatch(/^previousVersions\.effect\.paused/)
      submit()
      await waitFor(() => expect(onSubmit).toHaveBeenCalledWith({ old_certificate: 'after_deployment' }, { kind: 'renew' }))
    })

    it('keeps it, and says why, where a policy submits its revocation to approval', async () => {
      const { onSubmit } = show({ certificate: withDefault('ready', { old_certificate: 'keep', held_by: 'Two eyes' }) })
      expect(field('previousVersions.choice.label')).toBeDisabled()
      expect(said()).toContain('previousVersions.held')
      submit()
      await waitFor(() => expect(onSubmit).toHaveBeenCalledWith({ old_certificate: 'keep' }, { kind: 'renew' }))
    })

    it('refuses a number of days out of bounds, in place', async () => {
      const { onSubmit } = show({ certificate: withDefault('ready') })
      pick('after_days')
      const days = screen.getByLabelText('previousVersions.choice.days')
      fireEvent.change(days, { target: { value: '0' } })
      submit()
      expect(await screen.findByText('previousVersions.choice.daysInvalid')).toBeInTheDocument()
      expect(onSubmit).not.toHaveBeenCalled()
      fireEvent.change(days, { target: { value: '30' } })
      submit()
      await waitFor(() => expect(onSubmit).toHaveBeenCalledWith({ old_certificate: 'after_days', old_certificate_days: 30 }, { kind: 'renew' }))
    })

    it('sends an exposed key to the revocation', () => {
      const onRevoke = vi.fn()
      show({ certificate: withDefault('ready'), onRevoke })
      fireEvent.click(screen.getByRole('button', { name: 'previousVersions.compromisedRevoke' }))
      expect(onRevoke).toHaveBeenCalled()
    })
  })
})
