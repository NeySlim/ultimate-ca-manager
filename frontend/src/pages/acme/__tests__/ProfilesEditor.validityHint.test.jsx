/** Each ACME profile recalls under its row what its validity in days amounts to (#477). */
import { render, within } from '@testing-library/react'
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
    const days = long.querySelector('input[type="number"]')
    expect(days.getAttribute('aria-describedby')).toBe(within(long).getByTestId('validity-hint').id)
    expect(bad.querySelector('input[type="number"]').getAttribute('aria-describedby')).toBeNull()
  })
})
