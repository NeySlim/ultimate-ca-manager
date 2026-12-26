/**
 * HTTP Basic needs a password: a username saved without one leaves it off. The form refuses that
 * change before sending it, says why under the field, and leaves a state saved so before as it is.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'

const mocks = vi.hoisted(() => ({ getConfig: vi.fn(), getAll: vi.fn(), updateConfig: vi.fn(), showError: vi.fn() }))

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key) => key,
    i18n: { language: 'en', changeLanguage: vi.fn(), on: vi.fn(), off: vi.fn() },
  }),
  Trans: ({ children }) => children,
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))
vi.mock('../../contexts', () => ({
  useNotification: () => ({ showSuccess: vi.fn(), showError: mocks.showError, showInfo: vi.fn() }),
}))
vi.mock('../../hooks', () => ({
  usePermission: () => ({ hasPermission: () => true, canWrite: () => true }),
  useClipboard: () => ({ copy: vi.fn() }),
}))
vi.mock('../../services', () => ({
  estService: { getConfig: mocks.getConfig, getStats: vi.fn().mockResolvedValue({ data: {} }),
    updateConfig: mocks.updateConfig },
  casService: { getAll: mocks.getAll },
}))
vi.mock('../../components', async (orig) => ({
  ...(await orig()),
  ResponsiveLayout: ({ children }) => <div>{children}</div>,
}))

import { MemoryRouter } from 'react-router'
import ESTPage from '../ESTPage'
import { basicProblems } from '../est/estBasic'
import { apiContract } from '../../test/apiContract.js'
import './protocolViews'

const show = async (fields) => {
  const config = apiContract('est_config')
  mocks.getConfig.mockResolvedValue({ data: { ...config, enabled: true, ca_id: 1, ca_refid: 'ca-sign', ca_name: 'Signing CA', labels: {}, ...fields } })
  render(<MemoryRouter initialEntries={['/est-config?tab=config']}><ESTPage /></MemoryRouter>)
  return screen.findByLabelText('est.username')
}
const save = () => fireEvent.click(screen.getByText('common.save'))
// The error under a field, named by the field's aria-describedby
const fieldError = (key) => waitFor(() => {
  const node = document.getElementById(`err-set-${key}`)
  expect(node).not.toBeNull()
  expect(screen.getByLabelText(`est.${key}`)).toHaveAttribute('aria-invalid', 'true')
  return node.textContent
})

beforeEach(() => {
  vi.clearAllMocks()
  mocks.getAll.mockResolvedValue({ data: [{ id: 1, refid: 'ca-sign', name: 'Signing CA', has_private_key: true }] })
  mocks.updateConfig.mockResolvedValue({})
})

describe('basicProblems', () => {
  it('names the password when a username would be saved without one', () => {
    expect(basicProblems({ username: 'est', password: '' }, { username: '', password_set: false })).toEqual({ password: 'est.passwordRequired' })
    expect(basicProblems({ username: 'est', password: 'x' }, { username: '', password_set: false })).toEqual({})
    expect(basicProblems({ username: 'est2', password: '' }, { username: 'est', password_set: true })).toEqual({})
    expect(basicProblems({ username: '', password: 'x' }, { username: '', allow_empty_username: true, password_set: false })).toEqual({})
    expect(basicProblems({ username: '', password: '' }, { username: '', password_set: false })).toEqual({})
  })
  it('refuses a colon in a new username, leaves a saved state as it is', () => {
    expect(basicProblems({ username: 'a:b', password: 'x' }, { username: '' })).toEqual({ username: 'est.usernameColon' })
    expect(basicProblems({ username: ' legacy ', password: '' }, { username: 'legacy', password_set: false })).toEqual({})
  })
})

describe('ESTPage HTTP Basic credentials', () => {
  it('refuses a username without a password before sending, then sends it with one', async () => {
    const username = await show({ username: '', password_set: false })
    expect(screen.getByText('est.usernameHint')).toBeInTheDocument()
    fireEvent.change(username, { target: { value: ' device ' } })
    save()
    expect(await fieldError('password')).toBe('est.passwordRequired')
    expect(mocks.updateConfig).not.toHaveBeenCalled()

    fireEvent.change(screen.getByLabelText('est.password'), { target: { value: 'secret' } })
    expect(document.getElementById('err-set-password')).toBeNull()
    save()
    await waitFor(() => expect(mocks.updateConfig).toHaveBeenCalledTimes(1))
    expect(mocks.updateConfig.mock.calls[0][0]).toMatchObject({ username: 'device', password: 'secret' })
  })

  it('refuses a colon in the username', async () => {
    const username = await show({ username: '', password_set: false })
    fireEvent.change(username, { target: { value: 'a:b' } })
    fireEvent.change(screen.getByLabelText('est.password'), { target: { value: 'secret' } })
    save()
    expect(await fieldError('username')).toBe('est.usernameColon')
    expect(mocks.updateConfig).not.toHaveBeenCalled()
  })

  it('shows a saved username without password and still saves the other settings', async () => {
    await show({ username: 'legacy', password_set: false, response_include_chain: false })
    expect(screen.getByText('est.basicWithoutPassword')).toBeInTheDocument()
    fireEvent.click(screen.getByLabelText('est.responseIncludeChain'))
    save()
    await waitFor(() => expect(mocks.updateConfig).toHaveBeenCalledTimes(1))
    expect(mocks.updateConfig.mock.calls[0][0]).toMatchObject({ username: 'legacy', response_include_chain: true })
  })

  it('translates the server refusal by its reason, under the field it names', async () => {
    const username = await show({ username: '', password_set: true })
    mocks.updateConfig.mockRejectedValue(Object.assign(new Error('HTTP Basic authentication needs a password'), {
      status: 400, data: { details: { reason: 'est_password_required', field: 'password' } },
    }))
    fireEvent.change(username, { target: { value: 'device' } })
    save()
    expect(await fieldError('password')).toBe('est.passwordRequired')
    expect(mocks.showError).toHaveBeenCalledWith('est.passwordRequired')
  })
})
