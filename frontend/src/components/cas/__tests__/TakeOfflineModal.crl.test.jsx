/** Taking a CA offline says until when its CRL holds, and publishes a longer one while the key still signs. */
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import en from '../../../i18n/locales/en.json'
import { formatDate } from '../../../lib/utils'

const at = (key) => key.split('.').reduce((o, k) => o?.[k], en)
vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key, o) => String(at(key) ?? at(`${key}_other`) ?? key).replace(/\{\{(\w+)\}\}/g, (_, k) => o?.[k] ?? '') }),
  initReactI18next: { type: '3rdParty', init: () => {} },
}))
const state = vi.hoisted(() => ({ permissions: [], notify: { showSuccess: vi.fn(), showError: vi.fn() },
  crl: { getForCA: vi.fn(), configureCrl: vi.fn(), regenerate: vi.fn() } }))
vi.mock('../../../contexts/AuthContext', () => ({ useAuth: () => ({ permissions: state.permissions }) }))
vi.mock('../../../contexts', () => ({ useNotification: () => state.notify }))
vi.mock('../../../services', () => ({ casService: { takeOffline: vi.fn() }, crlService: state.crl }))

import { TakeOfflineModal } from '../TakeOfflineModal'

const inDays = (n) => new Date(Date.now() + n * 86400000).toISOString()
const show = () => render(<TakeOfflineModal open onClose={() => {}} ca={{ id: 3, common_name: 'Probe Root', has_private_key: true }} />)

beforeEach(() => {
  vi.clearAllMocks()
  state.permissions = ['*']
})

describe('the CRL of a CA about to go offline', () => {
  it('gives the end of the CRL in service, as a warning when it is near', async () => {
    const end = inDays(6)
    state.crl.getForCA.mockResolvedValue({ data: { next_update: end } })
    show()
    const notice = await screen.findByTestId('offline-crl')
    expect(notice).toHaveTextContent(`Its CRL ends on ${formatDate(end)}`)
    expect(notice).toHaveClass('warn')
    expect(state.crl.getForCA).toHaveBeenCalledWith(3)
  })

  it('says that a CA never had one, and that one has ended', async () => {
    state.crl.getForCA.mockResolvedValue({ data: null })
    const { unmount } = show()
    expect(await screen.findByTestId('offline-crl')).toHaveTextContent('This CA has no CRL')
    unmount()
    state.crl.getForCA.mockResolvedValue({ data: { next_update: inDays(-2) } })
    show()
    expect(await screen.findByTestId('offline-crl')).toHaveTextContent('Its CRL ended on')
  })

  it('publishes a longer one before the CA goes, then shows its end', async () => {
    const end = inDays(180)
    state.crl.getForCA.mockResolvedValue({ data: { next_update: inDays(6) } })
    state.crl.configureCrl.mockResolvedValue({})
    state.crl.regenerate.mockResolvedValue({ data: { next_update: end } })
    show()
    fireEvent.change(await screen.findByLabelText('Publish a long CRL first'), { target: { value: '180' } })
    fireEvent.click(screen.getByTestId('offline-crl-publish'))
    await waitFor(() => expect(screen.getByTestId('offline-crl')).toHaveTextContent(`Its CRL ends on ${formatDate(end)}`))
    expect(state.crl.configureCrl).toHaveBeenCalledWith(3, { validity_days: 180 })
    expect(state.crl.configureCrl.mock.invocationCallOrder[0]).toBeLessThan(state.crl.regenerate.mock.invocationCallOrder[0])
    expect(screen.getByTestId('offline-crl')).not.toHaveClass('warn')
  })

  it('keeps the former end and says why when the CRL is refused', async () => {
    const end = inDays(6)
    state.crl.getForCA.mockResolvedValue({ data: { next_update: end } })
    state.crl.configureCrl.mockRejectedValue(new Error('10 days at most'))
    show()
    fireEvent.click(await screen.findByTestId('offline-crl-publish'))
    await waitFor(() => expect(state.notify.showError).toHaveBeenCalledWith('10 days at most'))
    expect(state.crl.regenerate).not.toHaveBeenCalled()
    expect(screen.getByTestId('offline-crl')).toHaveTextContent(formatDate(end))
  })

  it('offers the publication to who may write CRLs only, and reads nothing without read:crl', async () => {
    state.permissions = ['read:cas', 'write:cas', 'read:crl']
    state.crl.getForCA.mockResolvedValue({ data: null })
    const { unmount } = show()
    await screen.findByTestId('offline-crl')
    expect(screen.queryByTestId('offline-crl-publish')).toBeNull()
    unmount()
    state.crl.getForCA.mockClear()
    state.permissions = ['read:cas', 'write:cas']
    show()
    expect(state.crl.getForCA).not.toHaveBeenCalled()
  })
})
