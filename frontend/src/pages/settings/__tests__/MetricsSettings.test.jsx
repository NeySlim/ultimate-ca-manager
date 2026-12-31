/** The /metrics endpoint: turned off only once confirmed, since its token goes with it. */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { act, fireEvent, render, screen } from '@testing-library/react'

vi.mock('react-i18next', async () => {
  const { enI18n } = await import('../../../test/enT')
  return { useTranslation: () => enI18n, Trans: ({ children }) => children }
})
const says = vi.hoisted(() => ({ showSuccess: vi.fn(), showError: vi.fn(), showConfirm: vi.fn() }))
vi.mock('../../../contexts', () => ({ useNotification: () => says, useMobile: () => ({ isMobile: false }) }))
const updateBulk = vi.hoisted(() => vi.fn())
vi.mock('../../../services', () => ({ settingsService: { updateBulk } }))
import MetricsSettings from '../MetricsSettings'

const onStored = vi.fn()
beforeEach(() => { vi.clearAllMocks(); updateBulk.mockResolvedValue({}); render(<MetricsSettings enabled writable onStored={onStored} />) })
const disable = () => act(async () => { fireEvent.click(screen.getByText('Disable')) })

describe('the metrics endpoint', () => {
  it('stays on while the question is refused', async () => {
    says.showConfirm.mockResolvedValue(false)
    await disable()
    expect(says.showConfirm).toHaveBeenCalledWith(expect.stringMatching(/token is deleted.*loses access to \/metrics at once/), expect.objectContaining({ variant: 'danger' }))
    expect(updateBulk).not.toHaveBeenCalled()
  })
  it('goes off once confirmed', async () => {
    says.showConfirm.mockResolvedValue(true)
    await disable()
    expect(updateBulk).toHaveBeenCalledWith({ metrics_token: '__disable__' })
    expect(onStored).toHaveBeenCalledWith({ metrics_enabled: false })
  })
})
