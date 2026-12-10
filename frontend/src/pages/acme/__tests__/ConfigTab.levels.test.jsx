/** The ACME default issuing CA list shows each CA's level (#492). */
import { it, expect, vi } from 'vitest'
import { render, screen, within } from '@testing-library/react'
import { levelT } from '../../../lib/__tests__/enLevelT'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: levelT }),
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))
vi.mock('../ProfilesEditor', () => ({ default: () => null }))
import ConfigTab from '../ConfigTab'

const key = { has_private_key: true }
const CAS = [
  { id: 1, refid: 'r', name: 'Acme', is_root: true, type: 'root', ...key },
  { id: 2, refid: 'm', name: 'Acme', is_root: false, type: 'intermediate', parent_id: 1, ...key },
  { id: 3, refid: 'l', name: 'Leaf', is_root: false, type: 'intermediate', parent_id: 2, ...key },
]

it('labels the options with their level and the parent of a same-named CA', () => {
  render(<ConfigTab acmeSettings={{ enabled: true, profiles: {} }} cas={CAS} updateSetting={vi.fn()} canWrite />)
  const field = screen.getByRole('combobox', { name: 'acme.defaultIssuingCA' }).closest('.field')
  const texts = within(field).getAllByRole('option').map((o) => o.textContent)
  expect(texts).toEqual(expect.arrayContaining([
    'Acme (Root)', 'Acme (Intermediate, level 1, parent: Acme)', 'Leaf (Intermediate, level 2)']))
})
