/** Renewing a selection says what becomes of the old certificates, and sends the choice it showed. */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'

const svc = vi.hoisted(() => ({ getById: vi.fn(), bulkRenew: vi.fn() }))
vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (key) => key }) }))
vi.mock('../useWebSocket', () => ({ useWebSocket: () => ({ muteToasts: vi.fn() }) }))
vi.mock('../../contexts', () => ({
  useNotification: () => ({ showSuccess: vi.fn(), showError: vi.fn(), showWarning: vi.fn(), showInfo: vi.fn() }),
}))
vi.mock('../../services', () => ({ casService: {}, certificatesService: svc, csrsService: {}, templatesService: {}, usersService: {} }))
vi.mock('../../pages/certificates/dialogs/RevokeDialog', () => ({ RevokeDialog: () => null }))

import { useBulkAction } from '../useBulkAction'

const ITEMS = [{ id: 1, cn: 'a' }, { id: 2, cn: 'b' }]
function Page() {
  const bulk = useBulkAction({ type: 'certificates', nameOf: (i) => i.cn })
  return <>{<button onClick={() => bulk.ask('renew', ITEMS)}>ask</button>}{bulk.dialogs}</>
}
const confirm = () => screen.getByRole('button', { name: 'common.renew' })

describe('a bulk renewal and the old certificates', () => {
  beforeEach(() => { vi.clearAllMocks(); svc.bulkRenew.mockResolvedValue({ data: { success: [1, 2], failed: [] } }) })

  it('starts on the default of the instance and sends the choice', async () => {
    svc.getById.mockResolvedValue({ data: { id: 1, old_certificate_default: { old_certificate: 'keep', deployment: 'ready' } } })
    render(<Page />)
    fireEvent.click(screen.getByText('ask'))
    expect(await screen.findByTestId('old-certificate-effect')).toHaveTextContent('previousVersions.effect.keep_any')
    fireEvent.change(document.getElementById('bulk-old'), { target: { value: 'after_days' } })
    fireEvent.change(document.getElementById('bulk-old_days'), { target: { value: '' } })
    expect(confirm()).toBeDisabled()
    fireEvent.change(document.getElementById('bulk-old_days'), { target: { value: '3' } })
    fireEvent.click(confirm())
    await waitFor(() => expect(svc.bulkRenew).toHaveBeenCalledWith([1, 2], expect.objectContaining({ body: { old_certificate: 'after_days', old_certificate_days: 3 } })))
  })

  it.each([[null, undefined], ['Two eyes', { old_certificate: 'keep' }]])('untouched, says %s of the default', async (held, body) => {
    svc.getById.mockResolvedValue({ data: { id: 1, old_certificate_default: { old_certificate: held ? 'keep' : 'after_deployment', deployment: 'ready', held_by: held } } })
    render(<Page />)
    fireEvent.click(screen.getByText('ask'))
    const effect = await screen.findByTestId('old-certificate-effect')
    expect(effect.textContent.includes('previousVersions.held')).toBe(!!held)
    expect(document.getElementById('bulk-old').disabled).toBe(!!held)
    fireEvent.click(confirm())
    await waitFor(() => expect(svc.bulkRenew).toHaveBeenCalled())
    // One of the selection may be held where the first is not: the server keeps that one, a choice sent would be refused
    expect(svc.bulkRenew.mock.calls[0][1].body).toEqual(body)
  })

  it('leaves the choice to the server when the default could not be read', async () => {
    svc.getById.mockRejectedValue(new Error('no'))
    render(<Page />)
    fireEvent.click(screen.getByText('ask'))
    await waitFor(() => expect(confirm()).not.toBeDisabled())
    fireEvent.click(confirm())
    await waitFor(() => expect(svc.bulkRenew).toHaveBeenCalled())
    expect(svc.bulkRenew.mock.calls[0][1]).not.toHaveProperty('body')
  })
})
