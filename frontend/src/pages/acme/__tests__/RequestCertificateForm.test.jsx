import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'

const getClientSettings = vi.fn()
const getEffective = vi.fn(() => Promise.resolve({ data: {} }))

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key) => key }),
}))

vi.mock('../../../contexts', () => ({
  useNotification: () => ({ showWarning: vi.fn() }),
}))

vi.mock('../../../services', () => ({
  acmeService: { getClientSettings: (...args) => getClientSettings(...args) },
  policiesService: { getEffective: (...args) => getEffective(...args) },
}))

import RequestCertificateForm from '../RequestCertificateForm'
import { clickOnceShown } from '../../../test/clickOnceShown'

const renderForm = (props = {}) => {
  const onSubmit = vi.fn()
  render(
    <RequestCertificateForm
      onSubmit={onSubmit}
      onPreflight={vi.fn()}
      onCancel={vi.fn()}
      dnsProviders={[]}
      defaultEnvironment="staging"
      defaultEmail="admin@example.com"
      {...props}
    />,
  )
  return onSubmit
}

const submit = () => {
  fireEvent.change(screen.getByLabelText(/^acme\.domains/), { target: { value: 'example.com' } })
  fireEvent.click(screen.getByText('acme.requestCertificate'))
}

describe('RequestCertificateForm key type', () => {
  beforeEach(() => {
    getClientSettings.mockReset()
  })

  it('starts from the key type configured for the ACME client', async () => {
    getClientSettings.mockResolvedValue({ data: { key_type: 'EC-P384' } })
    const onSubmit = renderForm()

    await waitFor(() => expect(screen.getByLabelText('acme.keyType').value).toBe('EC-P384'))
    submit()
    expect(onSubmit).toHaveBeenCalledWith(expect.objectContaining({ key_type: 'EC-P384' }))
  })

  it('leaves the choice to the server when the settings cannot be read', async () => {
    getClientSettings.mockRejectedValue(new Error('offline'))
    const onSubmit = renderForm()

    await waitFor(() => expect(getClientSettings).toHaveBeenCalled())
    submit()
    expect(onSubmit.mock.calls[0][0]).not.toHaveProperty('key_type')
  })

  it('keeps a type the user picked before the settings arrive', async () => {
    let resolve
    getClientSettings.mockReturnValue(new Promise((r) => { resolve = r }))
    const onSubmit = renderForm()

    fireEvent.change(screen.getByLabelText('acme.keyType'), { target: { value: 'RSA-4096' } })
    resolve({ data: { key_type: 'EC-P256' } })
    await waitFor(() => expect(getClientSettings).toHaveBeenCalled())
    await Promise.resolve()
    submit()
    expect(onSubmit).toHaveBeenCalledWith(expect.objectContaining({ key_type: 'RSA-4096' }))
  })

  it('uses a default passed by the caller without fetching', () => {
    const onSubmit = renderForm({ defaultKeyType: 'EC-P256' })

    expect(getClientSettings).not.toHaveBeenCalled()
    submit()
    expect(onSubmit).toHaveBeenCalledWith(expect.objectContaining({ key_type: 'EC-P256' }))
  })
})

describe('RequestCertificateForm Brainpool', () => {
  beforeEach(() => {
    getClientSettings.mockReset()
    getClientSettings.mockResolvedValue({ data: {} })
  })

  it('offers EC-BP256 and EC-BP384 only, with the compatibility notice once picked', () => {
    renderForm()
    const values = Array.from(screen.getByLabelText('acme.keyType').options).map((o) => o.value).filter(Boolean)
    expect(values.filter(v => v.startsWith('EC-BP'))).toEqual(['EC-BP256', 'EC-BP384'])
    expect(screen.queryByRole('note')).toBeNull()
    fireEvent.change(screen.getByLabelText('acme.keyType'), { target: { value: 'EC-BP384' } })
    expect(screen.getAllByRole('note').map((n) => n.textContent)).toEqual(['acme.publicCaKeyWarning', 'common.keyGroups.brainpoolWarning'])
  })

  it('says of an ML-DSA key too that public CAs generally refuse it, and of no usual key', () => {
    renderForm()
    const pick = (value) => fireEvent.change(screen.getByLabelText('acme.keyType'), { target: { value } })
    pick('ML-DSA-65')
    expect(screen.getByRole('note').textContent).toBe('acme.publicCaKeyWarning')
    for (const usual of ['RSA-4096', 'EC-P384']) { pick(usual); expect(screen.queryByRole('note')).toBeNull() }
  })

  it('accepts a configured Brainpool default', () => {
    const onSubmit = renderForm({ defaultKeyType: 'EC-BP256' })
    submit()
    expect(onSubmit).toHaveBeenCalledWith(expect.objectContaining({ key_type: 'EC-BP256' }))
  })
})

describe('RequestCertificateForm ML-DSA', () => {
  const offered = () => Array.from(screen.getByLabelText('acme.keyType').options).map((o) => o.value).filter(Boolean)
  const PQ = ['ML-DSA-44', 'ML-DSA-65', 'ML-DSA-87']

  beforeEach(() => {
    getClientSettings.mockReset()
    getClientSettings.mockResolvedValue({ data: {} })
    getEffective.mockReset()
  })

  it('offers the three ML-DSA levels and sends the one picked', () => {
    getEffective.mockResolvedValue({ data: {} })
    const onSubmit = renderForm()
    expect(offered()).toEqual(expect.arrayContaining(PQ))
    fireEvent.change(screen.getByLabelText('acme.keyType'), { target: { value: 'ML-DSA-65' } })
    submit()
    expect(onSubmit).toHaveBeenCalledWith(expect.objectContaining({ key_type: 'ML-DSA-65' }))
  })

  it.each([['in FIPS mode', { fips: true }], ['on a build without it', { ml_dsa: false }]])(
    'offers no ML-DSA %s, and drops a configured one', async (_name, effective) => {
      getEffective.mockResolvedValue({ data: effective })
      const onSubmit = renderForm({ defaultKeyType: 'ML-DSA-87' })
      await waitFor(() => expect(offered().filter(v => PQ.includes(v))).toEqual([]))
      expect(offered()).toContain('EC-P256')
      await waitFor(() => expect(screen.getByLabelText('acme.keyType').value).toBe(''))
      submit()
      expect(onSubmit.mock.calls[0][0]).not.toHaveProperty('key_type')
    })

  it('never sends a key the form no longer offers, from the moment the policies are known', async () => {
    let answer
    getEffective.mockReturnValue(new Promise((resolve) => { answer = resolve }))
    const onSubmit = renderForm()
    fireEvent.change(screen.getByLabelText('acme.keyType'), { target: { value: 'ML-DSA-65' } })
    fireEvent.change(screen.getByLabelText(/^acme\.domains/), { target: { value: 'example.com' } })
    const clicked = clickOnceShown(() => !offered().includes('ML-DSA-65'), () => screen.getByText('acme.requestCertificate'))
    await waitFor(() => expect(getEffective).toHaveBeenCalled())
    answer({ data: { fips: true } })
    await clicked
    expect(onSubmit).toHaveBeenCalledTimes(1)
    expect(onSubmit.mock.calls[0][0]).not.toHaveProperty('key_type')
  })

  it('goes back to the key configured for the client when the one picked is withdrawn', async () => {
    let answer
    getEffective.mockReturnValue(new Promise((resolve) => { answer = resolve }))
    getClientSettings.mockResolvedValue({ data: { key_type: 'EC-P384' } })
    const onSubmit = renderForm()
    fireEvent.change(screen.getByLabelText('acme.keyType'), { target: { value: 'ML-DSA-65' } })
    await waitFor(() => expect(getEffective).toHaveBeenCalled())
    answer({ data: { fips: true } })
    await waitFor(() => expect(screen.getByLabelText('acme.keyType').value).toBe('EC-P384'))
    submit()
    expect(onSubmit).toHaveBeenCalledWith(expect.objectContaining({ key_type: 'EC-P384' }))
  })
})

describe('RequestCertificateForm double submit', () => {
  beforeEach(() => {
    getClientSettings.mockReset()
    getClientSettings.mockResolvedValue({ data: {} })
  })

  it('sends one request while the first is pending, its button disabled, then allows another', async () => {
    let release
    const onSubmit = vi.fn(() => new Promise((r) => { release = r }))
    renderForm({ onSubmit, defaultKeyType: 'EC-P256' })
    fireEvent.change(screen.getByLabelText(/^acme\.domains/), { target: { value: 'example.com' } })
    const button = screen.getByText('acme.requestCertificate').closest('button')
    fireEvent.click(button)
    fireEvent.click(button)
    fireEvent.submit(button.closest('form'))
    expect(onSubmit).toHaveBeenCalledTimes(1)
    await waitFor(() => expect(button).toBeDisabled())
    expect(button).toHaveAttribute('aria-busy', 'true')
    release()
    await waitFor(() => expect(button).not.toBeDisabled())
    fireEvent.click(button)
    expect(onSubmit).toHaveBeenCalledTimes(2)
  })
})

describe('RequestCertificateForm CA accounts', () => {
  it('names the Let\'s Encrypt environment of an account and none for another CA', () => {
    getClientSettings.mockResolvedValue({ data: {} })
    renderForm({ caAccounts: [
      { id: 1, label: 'LE', environment: 'production', is_registered: true },
      { id: 2, label: 'ZeroSSL', environment: 'custom', is_registered: true },
    ] })
    const labels = [...screen.getByLabelText('acme.certificateAuthority').options].map((o) => o.textContent)
    expect(labels).toContain('LE (acme.production)')
    expect(labels).toContain('ZeroSSL')
  })
})
