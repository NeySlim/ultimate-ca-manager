/**
 * The ACME server offers the private-address switch its challenge validation
 * reads; it used to be settable only in the database.
 */
import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key) => key }),
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))
vi.mock('../ProfilesEditor', () => ({ default: () => null }))

import ConfigTab from '../ConfigTab'
import { apiContract } from '../../../test/apiContract'

const toggle = () => screen.getByText('acme.allowPrivateIps').closest('label').querySelector('input[type="checkbox"]')

describe('ConfigTab private addresses', () => {
  it('shows on what the server answers before any save, and saves a change', () => {
    const updateSetting = vi.fn()
    render(<ConfigTab acmeSettings={apiContract('settings_defaults').acme} cas={[]} updateSetting={updateSetting} canWrite />)
    expect(toggle().checked).toBe(true)
    fireEvent.click(toggle())
    expect(updateSetting).toHaveBeenCalledWith('allow_private_ips', false)
  })

  it('reflects a stored off', () => {
    render(<ConfigTab acmeSettings={{ enabled: true, profiles: {}, allow_private_ips: false }} cas={[]}
      updateSetting={vi.fn()} canWrite />)
    expect(toggle().checked).toBe(false)
  })
})
