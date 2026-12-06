/** Each ACME profile recalls under its row what its validity in days amounts to (#477). */
import { fireEvent, render, within } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key, o) => (o ? `${key}:${JSON.stringify(o)}` : key) }),
  initReactI18next: { type: '3rdParty', init: () => {} },
}))

import ProfilesEditor from '../ProfilesEditor'

describe('ProfilesEditor validity reminder', () => {
  it('draws one per profile with a valid count of days', () => {
    render(<ProfilesEditor value={{ short: { validity_days: 90, digest: 'sha256' }, long: { validity_days: 398, digest: 'sha256' }, bad: { validity_days: '', digest: 'sha256' } }}
      onChange={() => {}} templates={[]} />)
    const [short, long, bad] = document.querySelectorAll('.profile-row')
    expect(within(short).getByTestId('validity-hint').textContent).toContain('time.long.months:{\\"count\\":3}')
    expect(within(long).getByTestId('validity-hint').textContent).toMatch(/time\.long\.yearsMonths:.*time\.long\.years:.*count.*1.*time\.long\.months:.*count.*1/)
    expect(within(bad).queryByTestId('validity-hint')).toBeNull()
    const days = long.querySelector('#acme-profile-days-1')
    expect(days.getAttribute('aria-describedby')).toBe(within(long).getByTestId('validity-hint').id)
    expect(bad.querySelector('#acme-profile-days-2').getAttribute('aria-describedby')).toBeNull()
  })
})

describe('ProfilesEditor duration (#477)', () => {
  it('reads a profile stored in seconds in its unit, and sends another unit as validity_seconds only', () => {
    const onChange = vi.fn()
    render(<ProfilesEditor value={{ hourly: { validity_days: 1, validity_seconds: 3600, digest: 'sha256' }, web: { validity_days: 90, digest: 'sha256' } }}
      onChange={onChange} templates={[]} />)
    const [hourly, web] = document.querySelectorAll('.profile-row')
    expect(hourly.querySelector('#acme-profile-days-0')).toHaveValue('1')
    expect(within(hourly).getByRole('combobox', { name: 'common.duration.unit' })).toHaveValue('hours')
    fireEvent.change(within(web).getByRole('combobox', { name: 'common.duration.unit' }), { target: { value: 'minutes' } })
    const sent = onChange.mock.calls.at(-1)[0]
    expect(sent.web).toMatchObject({ validity_seconds: 5400 })
    expect(sent.web).not.toHaveProperty('validity_days')
    expect(sent.hourly).toMatchObject({ validity_seconds: 3600 })
    expect(sent.hourly).not.toHaveProperty('validity_days')
    fireEvent.change(within(web).getByRole('combobox', { name: 'common.duration.unit' }), { target: { value: 'days' } })
    expect(onChange.mock.calls.at(-1)[0].web).toEqual({ description: '', validity_days: 90, validity_seconds: null, digest: 'sha256', template_id: null })
    // An hour profile set to one day: the same day ceiling, so the stored seconds must be cleared
    fireEvent.change(within(hourly).getByRole('combobox', { name: 'common.duration.unit' }), { target: { value: 'days' } })
    expect(onChange.mock.calls.at(-1)[0].hourly).toMatchObject({ validity_days: 1, validity_seconds: null })
  })

  it('says under 60 seconds that a certificate lasts at least that', () => {
    render(<ProfilesEditor value={{ p: { validity_days: 1, validity_seconds: 30, digest: 'sha256' } }} onChange={() => {}} templates={[]} />)
    const row = document.querySelector('.profile-row')
    expect(within(row).getByText('common.duration.tooShort')).toBeInTheDocument()
    expect(row.querySelector('#acme-profile-days-0')).toHaveAttribute('aria-invalid', 'true')
  })
})
