/** The connection test passes on the answer's verdict (success, or the older status), not on the absence of an HTTP error. */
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

  it('reports a pass on data.success alone', async () => {
    apiClient.post.mockResolvedValueOnce({ data: { success: true, message: 'LDAP connection successful' } })
    runTest()
    await waitFor(() => expect(notificationSpies.showSuccess).toHaveBeenCalledWith('sso.testConnectionSuccess'))
    expect(notificationSpies.showError).not.toHaveBeenCalled()
  })

  it('shows the server\'s message for a failed test answered 400, never a pass', async () => {
    apiClient.post.mockRejectedValueOnce(Object.assign(new Error('LDAP connection failed. Check server address'), {
      status: 400, data: { type: 'urn:ucm:problem:connection-test-failed', details: { reason: 'unreachable' } },
    }))
    runTest()
    await waitFor(() => expect(notificationSpies.showError).toHaveBeenCalledWith('LDAP connection failed. Check server address'))
    expect(notificationSpies.showSuccess).not.toHaveBeenCalled()
  })

  it('shows the server\'s message for a 200 that says success: false (an older node)', async () => {
    apiClient.post.mockResolvedValueOnce({ data: { success: false, status: 'success', message: 'bind refused' } })
    runTest()
    await waitFor(() => expect(notificationSpies.showError).toHaveBeenCalledWith('bind refused'))
    expect(notificationSpies.showSuccess).not.toHaveBeenCalled()
  })

  it('reports a failure for a 200 that carries no success status', async () => {
    apiClient.post.mockResolvedValueOnce({ data: {} })
    runTest()
    await waitFor(() => expect(notificationSpies.showError).toHaveBeenCalledWith('sso.testConnectionFailed'))
    expect(notificationSpies.showSuccess).not.toHaveBeenCalled()
  })
})
