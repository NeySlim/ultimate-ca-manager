/** The state line of a protocol: works or not, with which authority, at which address, when it last served and last failed. */
import { describe, it, expect, vi } from 'vitest'
import { render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (k, o) => (o ? `${k} ${JSON.stringify(o)}` : k), i18n: { language: 'en' } }),
}))
vi.mock('../../../stores/timezoneStore', () => ({ getAppTimezone: () => 'UTC' }))
vi.mock('../../../contexts', () => ({ useNotification: () => ({ showSuccess: vi.fn() }) }))

import { ProtocolStatus } from '../ProtocolStatus'

const show = (props) => {
  render(<MemoryRouter><ProtocolStatus label="ACME server" {...props} /></MemoryRouter>)
  return screen.getByRole('region', { name: 'ACME server' })
}
const cell = (band, key) => {
  const dt = within(band).queryByText(`protocols.status.${key}`)
  return dt && dt.nextElementSibling
}
const ago = (hours) => new Date(Date.now() - hours * 3600000).toISOString()

describe('ProtocolStatus', () => {
  it('says the service is active, its authority, its address to copy and its last operation', () => {
    const band = show({ enabled: true, authority: { name: 'Web CA', to: '/cas?item=3' }, address: 'https://pki.example.com/acme/directory', lastOperation: ago(3) })
    expect(cell(band, 'state')).toHaveTextContent('protocols.status.active')
    expect(within(cell(band, 'authority')).getByRole('link', { name: 'Web CA' })).toHaveAttribute('href', '/cas?item=3')
    expect(cell(band, 'address')).toHaveTextContent('https://pki.example.com/acme/directory')
    expect(within(cell(band, 'address')).getByRole('button', { name: /copy/i })).toBeInTheDocument()
    expect(cell(band, 'lastOperation')).toHaveTextContent('time.compact.hoursAgo {"count":3}')
    expect(cell(band, 'lastFailure')).toBeNull()
  })

  it('a service that never served says so, and draws no failure', () => {
    const band = show({ enabled: true, authority: { name: 'Web CA' }, lastOperation: null, lastFailure: null })
    expect(cell(band, 'lastOperation')).toHaveTextContent('protocols.status.none')
    expect(cell(band, 'lastFailure')).toBeNull()
    expect(cell(band, 'address')).toBeNull()
  })

  it('what is missing takes the place of the state and leads to the fix', () => {
    const band = show({ enabled: true, needsCa: '/est-config?tab=config', authority: null })
    expect(cell(band, 'state').querySelector('.badge.warn')).toHaveTextContent('protocols.status.needsCa')
    expect(cell(band, 'state')).not.toHaveTextContent('protocols.status.active')
    expect(within(band).getByRole('link', { name: 'protocols.status.chooseCa' })).toHaveAttribute('href', '/est-config?tab=config')
    // The authority is the missing piece: no second cell says it again
    expect(cell(band, 'authority')).toBeNull()
  })

  it('another missing piece than the authority says its own name, beside the authority', () => {
    const band = show({ enabled: true, authority: { name: 'Web CA' }, needs: { label: 'Needs a signer', action: 'Generate', to: '/tsa-config?tab=config' } })
    expect(cell(band, 'state').querySelector('.badge.warn')).toHaveTextContent('Needs a signer')
    expect(within(band).getByRole('link', { name: 'Generate' })).toHaveAttribute('href', '/tsa-config?tab=config')
    expect(cell(band, 'authority')).toHaveTextContent('Web CA')
  })

  it('a service turned off says Off, never « Needs a CA », and leads to its switch', () => {
    const band = show({ enabled: false, needsCa: '/x', turnOn: '/est-config?tab=config' })
    expect(cell(band, 'state').querySelector('.badge.muted')).toHaveTextContent('protocols.status.off')
    expect(within(band).getByRole('link', { name: 'protocols.status.turnOn' })).toHaveAttribute('href', '/est-config?tab=config')
  })

  it('a failure newer than any success is marked by an icon and words, an older one stays quiet', () => {
    const late = show({ enabled: true, lastOperation: ago(3), lastFailure: ago(3) })
    expect(cell(late, 'lastFailure').querySelector('.is-late .icon')).not.toBeNull()
    document.body.innerHTML = ''
    const old = show({ enabled: true, lastOperation: ago(3), lastFailure: ago(90) })
    expect(cell(old, 'lastFailure')).toHaveTextContent('time.compact.daysAgo {"count":3}')
    expect(cell(old, 'lastFailure').querySelector('.is-late')).toBeNull()
  })

  it('takes the facts a page adds', () => {
    const band = show({ enabled: true, facts: [{ id: 'pending', label: 'Pending', value: '4' }] })
    expect(within(band).getByText('Pending').nextElementSibling).toHaveTextContent('4')
  })
})
