/** The default CA list of the SCEP page shows each CA's level (#492). */
import { describe, it, expect, vi, beforeAll } from 'vitest'
import { render, screen, fireEvent, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import './pageRenderingSetup.jsx'
import { levelT } from '../../lib/__tests__/enLevelT'
import { scepService } from '../../services/scep.service'
import { casService } from '../../services/cas.service'

// The shared setup's `t` drops the options; this one exposes the count.
vi.doMock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key, opts) => (key.startsWith('cas.level.') ? levelT(key, opts) : opts?.count !== undefined ? `${key}:${opts.count}` : key),
    i18n: { language: 'en', changeLanguage: vi.fn(), on: vi.fn(), off: vi.fn() },
  }),
  Trans: ({ children }) => children,
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))

vi.doMock('../../hooks', async (orig) => ({
  ...(await orig()),
  usePermission: () => ({ canWrite: () => true, canDelete: () => true, hasPermission: () => true, canRead: () => true }),
}))


const key = { has_private_key: true }
const CAS = [
  { id: 1, refid: 'r', name: 'Acme', is_root: true, type: 'root', ...key },
  { id: 2, refid: 'm', name: 'Acme', is_root: false, type: 'intermediate', parent_id: 1, ...key },
  { id: 3, refid: 'l', name: 'Leaf', is_root: false, type: 'intermediate', parent_id: 2, ...key },
]

let SCEPPage
beforeAll(async () => { SCEPPage = (await import('../SCEPPage')).default })

async function openPicker(savedCaId, enabled = true) {
  Object.assign(scepService, {
    getConfig: vi.fn().mockResolvedValue({ data: { enabled, ca_id: savedCaId, challenge_validity_range: [1, 720] } }),
    getRequests: vi.fn().mockResolvedValue({ data: [] }),
    getStats: vi.fn().mockResolvedValue({ data: {} }),
    getProfiles: vi.fn().mockResolvedValue({ data: [] }),
    getChallenge: vi.fn().mockResolvedValue({ data: {} }),
    getChallengeStates: vi.fn().mockResolvedValue({ data: [] }),
  })
  casService.getAll.mockResolvedValue({ data: CAS })
  render(<MemoryRouter initialEntries={['/scep-config?tab=config']}><SCEPPage /></MemoryRouter>)
  return (await screen.findByRole('combobox', { name: 'common.issuingCA' })).closest('.field')
}

const optionValues = (box) => within(box).getAllByRole('option').map((o) => o.textContent)

describe('SCEPPage default CA levels (#492)', () => {
  it('labels the options with their level and the parent of a same-named CA', async () => {
    const box = await openPicker(undefined)
    expect(optionValues(box)).toEqual(['common.none', ...['Acme (Root)', 'Acme (Intermediate, level 2, parent: Acme)', 'Leaf (Intermediate, level 3)']])
  })
})
