/** The issuing CA list of the issue form says which CA is the root and which an intermediate (#492). */
import { it, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import { LABEL } from './issueFormTestUtils'
import { levelT } from '../../../lib/__tests__/enLevelT'

vi.mock('../../../services', () => ({
  templatesService: { getAll: vi.fn(() => Promise.resolve({ data: [] })), getForCA: vi.fn(() => Promise.resolve({ data: [] })) },
  ekuService: { getKnown: vi.fn().mockResolvedValue({ data: { ekus: [] } }) },
  policiesService: { getEffective: vi.fn().mockResolvedValue({ data: null }) },
  toolsService: { decodeCsr: vi.fn() },
}))

import { IssueCertificateForm } from '../IssueCertificateForm'

const key = { has_private_key: true }
const CAS = [
  { id: 1, refid: 'r', descr: 'Acme', is_root: true, type: 'root', ...key },
  { id: 2, refid: 'm', descr: 'Acme', is_root: false, type: 'intermediate', parent_id: 1, ...key },
  { id: 3, refid: 'l', descr: 'Leaf', is_root: false, type: 'intermediate', parent_id: 2, ...key },
]

it('labels each issuing CA with its level and tells same-named ones apart by parent', () => {
  render(<IssueCertificateForm cas={CAS} onCancel={() => {}} onSubmit={vi.fn()} t={levelT} />)
  const texts = [...screen.getByLabelText(LABEL.ca).querySelectorAll('option')].map((o) => o.textContent)
  expect(texts).toEqual(expect.arrayContaining([
    'Acme (Root)', 'Acme (Intermediate, level 1, parent: Acme)', 'Leaf (Intermediate, level 2)']))
})
