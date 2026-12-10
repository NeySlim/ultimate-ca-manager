/** The ACME proxy domain issuing CA list shows each CA's level (#492). */
import { it, expect, vi } from 'vitest'
import { render, screen, within } from '@testing-library/react'
import { levelT } from '../../../lib/__tests__/enLevelT'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: levelT, i18n: { language: 'en' } }),
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))

import DomainForm from '../DomainForm'

const key = { has_private_key: true }
const CAS = [
  { id: 1, refid: 'r', common_name: 'Acme', descr: 'Acme', name: 'Acme', is_root: true, type: 'root', ...key },
  { id: 2, refid: 'm', common_name: 'Acme', descr: 'Acme', name: 'Acme', is_root: false, type: 'intermediate', parent_id: 1, ...key },
  { id: 3, refid: 'l', common_name: 'Leaf', descr: 'Leaf', name: 'Leaf', is_root: false, type: 'intermediate', parent_id: 2, ...key },
]
const EXPECTED = ['Acme (Root)', 'Acme (Intermediate, level 2, parent: Acme)', 'Leaf (Intermediate, level 3)']
const texts = (field) => within(field).getAllByRole('option').filter((o) => o.value).map((o) => o.textContent)

it('labels the issuing CA options with their level and the parent of a same-named CA', () => {
  render(<DomainForm dnsProviders={[{ id: 9, name: 'dns', provider_type: 'x' }]} cas={CAS} onSubmit={vi.fn()} onCancel={vi.fn()} />)
  expect(texts(screen.getByLabelText('acme.issuingCA').closest('.field'))).toEqual(EXPECTED)
})
