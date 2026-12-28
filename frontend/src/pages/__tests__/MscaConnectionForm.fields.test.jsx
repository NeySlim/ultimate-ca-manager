/** Microsoft CA form: every field shown has an effect on the server. */
import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import './pageRenderingSetup.jsx'

import MscaConnectionForm from '../settings/MscaConnectionForm'

const BASE = { id: 4, name: 'ADCS', server: 'adcs.corp.example', auth_method: 'basic', username: 'u',
  password: '***', verify_ssl: true, ca_bundle: '', winrm_host: '', winrm_port: 5986,
  winrm_use_ssl: true, winrm_verify_ssl: true, winrm_transport: 'kerberos' }

const renderForm = (over = {}) => render(
  <MscaConnectionForm connection={{ ...BASE, ...over }} onSave={vi.fn()} onCancel={() => {}} />)

describe('Microsoft CA form fields', () => {
  it('offers the CA bundle while TLS verification is on', () => {
    renderForm({ verify_ssl: true })
    expect(screen.getByText('msca.caBundle')).toBeInTheDocument()
  })

  it('hides the CA bundle while TLS verification is off (it is not used then)', () => {
    renderForm({ verify_ssl: false })
    expect(screen.queryByText('msca.caBundle')).not.toBeInTheDocument()
  })

  it('has no HTTPS switch: the enrollment client only speaks HTTPS', () => {
    const onSave = vi.fn()
    const { container } = render(
      <MscaConnectionForm connection={{ ...BASE }} onSave={onSave} onCancel={() => {}} />)
    expect(screen.queryByText('msca.useSsl')).not.toBeInTheDocument()
    fireEvent.submit(container.querySelector('form'))
    expect(onSave).toHaveBeenCalledTimes(1)
    expect(onSave.mock.calls[0][0]).not.toHaveProperty('use_ssl')
  })

  it('offers no file to who may not have one read (write:certificates)', () => {
    const { unmount } = render(<MscaConnectionForm connection={{ ...BASE, auth_method: 'certificate' }} canReadFile={false} onSave={vi.fn()} onCancel={() => {}} />)
    expect(screen.queryByText('certInput.modeUpload')).toBeNull()
    expect(screen.getByText('certInput.modePaste')).toBeInTheDocument()
    unmount()
    renderForm({ auth_method: 'certificate' })
    expect(screen.getByText('certInput.modeUpload')).toBeInTheDocument()
  })

  it('draws the client certificate picker in the form\'s own fields', () => {
    renderForm({ auth_method: 'certificate' })
    expect(screen.getByRole('group', { name: 'certInput.source' })).toHaveClass('segmented')
    expect(screen.getByRole('group', { name: 'certInput.source' }).closest('.form-fields')).toBeTruthy()
  })
})
