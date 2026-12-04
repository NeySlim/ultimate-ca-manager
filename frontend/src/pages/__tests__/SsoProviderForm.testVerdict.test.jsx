/** The connection test passes on the answer's `status`, not on the absence of an HTTP error. */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { notificationSpies } from './pageRenderingSetup.jsx'
import { apiClient } from '../../services/apiClient'

import SsoProviderForm from '../settings/SsoProviderForm'

const LDAP = { id: 5, name: 'Corp LDAP', provider_type: 'ldap', ldap_server: 'ldap.example.com',
  ldap_port: 636, ldap_use_ssl: true, ldap_verify_ssl: true, ldap_bind_dn: 'cn=svc',
  ldap_bind_password: '***' }

const runTest = () => {
  render(<SsoProviderForm provider={LDAP} onSave={vi.fn()} onCancel={() => {}} />)
  fireEvent.click(screen.getByRole('button', { name: /sso\.testConnection/ }))
}

beforeEach(() => { vi.clearAllMocks() })

describe('SSO provider connection test verdict', () => {
  it('reports a pass when the answer says success', async () => {
    apiClient.post.mockResolvedValueOnce({ data: { status: 'success', message: 'LDAP connection successful' } })
    runTest()
    await waitFor(() => expect(notificationSpies.showSuccess).toHaveBeenCalledWith('sso.testConnectionSuccess'))
    expect(apiClient.post).toHaveBeenCalledWith('/sso/providers/5/test')
    expect(notificationSpies.showError).not.toHaveBeenCalled()
  })

  it('reports a failure for a 200 that carries no success status', async () => {
    apiClient.post.mockResolvedValueOnce({ data: {} })
    runTest()
    await waitFor(() => expect(notificationSpies.showError).toHaveBeenCalledWith('sso.testConnectionFailed'))
    expect(notificationSpies.showSuccess).not.toHaveBeenCalled()
  })
})
