/**
 * HSM provider form: saving without retyping a secret keeps the stored one.
 * The API masks each secret as '***' and keeps the stored value on that sentinel;
 * an empty string would overwrite it.
 */
import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import './pageRenderingSetup.jsx'

import { ProviderModal } from '../hsm/HsmModals'

const CASES = [
  ['pkcs11', { pkcs11_library_path: '/usr/lib/softhsm/libsofthsm2.so', pkcs11_token_label: 'UCM-Default', pkcs11_pin: '***' }, 'user_pin'],
  ['aws-cloudhsm', { aws_cluster_id: 'c-1', aws_crypto_user: 'cu', aws_crypto_password: '***' }, 'hsm_password'],
  ['azure-keyvault', { azure_vault_url: 'https://v.vault.azure.net', azure_client_secret: '***' }, 'client_secret'],
  ['openbao', { openbao_url: 'https://bao.example', openbao_token: '***' }, 'token'],
  ['google-kms', { gcp_project_id: 'p', gcp_keyring: 'r', gcp_credentials_json: '***' }, 'service_account_json'],
]

describe('HSM provider form, stored secrets', () => {
  it.each(CASES)('%s: a save without retyping sends the kept sentinel', async (type, fields, key) => {
    const onSave = vi.fn()
    render(<ProviderModal provider={{ id: 1, name: 'P', provider_type: type, ...fields }}
                          hsmStatus={null} onSave={onSave} onClose={() => {}} />)
    fireEvent.click(screen.getByRole('button', { name: 'common.save' }))
    await waitFor(() => expect(onSave).toHaveBeenCalled())
    expect(onSave.mock.calls[0][0].config[key]).toBe('***')
  })

  it('offers no "Enable provider" switch: the state follows the connection test', () => {
    render(<ProviderModal provider={null} hsmStatus={null} onSave={() => {}} onClose={() => {}} />)
    expect(screen.queryByText('common.enableProvider')).toBeNull()
  })
  it('google-kms: a pasted service account key is sent, none means default credentials', async () => {
    const onSave = vi.fn()
    render(<ProviderModal provider={{ id: 2, name: 'G', provider_type: 'google-kms', gcp_project_id: 'p' }}
                          hsmStatus={null} onSave={onSave} onClose={() => {}} />)
    fireEvent.click(screen.getByRole('button', { name: 'common.save' }))
    await waitFor(() => expect(onSave).toHaveBeenCalledTimes(1))
    expect(onSave.mock.calls[0][0].config).not.toHaveProperty('service_account_json')
    fireEvent.change(screen.getByPlaceholderText('{"type":"service_account", ...}'), { target: { value: '{"type": "service_account"}' } })
    fireEvent.click(screen.getByRole('button', { name: 'common.save' }))
    await waitFor(() => expect(onSave).toHaveBeenCalledTimes(2))
    expect(onSave.mock.calls[1][0].config.service_account_json).toBe('{"type": "service_account"}')
  })

  it('google-kms: a stored key can be removed for the default credentials', async () => {
    const onSave = vi.fn()
    render(<ProviderModal provider={{ id: 3, name: 'G', provider_type: 'google-kms', gcp_project_id: 'p',
                                      gcp_credentials_json: '***' }}
                          hsmStatus={null} onSave={onSave} onClose={() => {}} />)
    fireEvent.click(screen.getByText('hsm.gcpConfig.useDefaultCredentials'))
    fireEvent.click(screen.getByRole('button', { name: 'common.save' }))
    await waitFor(() => expect(onSave).toHaveBeenCalled())
    expect(onSave.mock.calls[0][0].config).not.toHaveProperty('service_account_json')
  })
})
