/** The policy form's target CA list shows each CA's level (#492). */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render as rtl, screen, fireEvent, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { levelT } from '../../lib/__tests__/enLevelT'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key, opts) => (key.startsWith('cas.level.') ? levelT(key, opts) : opts && opts.count !== undefined ? `${key}:${opts.count}` : key),
    i18n: { language: 'fr', changeLanguage: vi.fn(), on: vi.fn(), off: vi.fn() },
  }),
  Trans: ({ i18nKey }) => i18nKey,
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))
const notify = vi.hoisted(() => ({ showSuccess: vi.fn(), showError: vi.fn() }))
const perms = vi.hoisted(() => ({ write: true, del: true }))
const mobile = vi.hoisted(() => ({ isMobile: false }))
vi.mock('../../contexts', () => ({ useNotification: () => notify, useMobile: () => mobile }))
vi.mock('../../contexts/MobileContext', () => ({ useMobile: () => mobile }))
vi.mock('../../hooks', async () => {
  const persisted = await vi.importActual('../../hooks/usePersistedState')
  return {
    usePersistedState: persisted.usePersistedState,
    usePermission: () => ({ canRead: () => true, canWrite: () => perms.write, canDelete: () => perms.del, hasPermission: () => true }),
  }
})
vi.mock('../../lib/policyAlgorithms', () => ({ useKeyPlatform: () => ({ fips: false, fipsKeys: null }) }))
const svc = vi.hoisted(() => ({ list: vi.fn(), create: vi.fn(), update: vi.fn(), toggle: vi.fn(), delete: vi.fn() }))
vi.mock('../../services', () => ({
  policiesService: svc,
  casService: { getAll: vi.fn().mockResolvedValue({ data: [
    { id: 1, common_name: 'Acme', is_root: true, type: 'root' },
    { id: 2, common_name: 'Acme', is_root: false, type: 'intermediate', parent_id: 1 },
    { id: 3, common_name: 'Leaf', is_root: false, type: 'intermediate', parent_id: 2 },
  ] }) },
  groupsService: { getAll: vi.fn().mockResolvedValue({ data: [] }) },
}))

import { renderAtUrl } from '../../test/dockUrl'
import PoliciesPage from '../PoliciesPage'

const render = (ui) => rtl(<MemoryRouter>{ui}</MemoryRouter>)

describe('policy form target CA levels (#492)', () => {
  beforeEach(() => { svc.list.mockResolvedValue({ data: [] }) })

  it('labels the options with their level and the parent of a same-named CA', async () => {
    render(<PoliciesPage />)
    fireEvent.click(await screen.findByText('policies.createPolicy'))
    const select = await screen.findByLabelText('policies.targetCA')
    await waitFor(() => expect([...select.options].filter((o) => o.value).map((o) => o.textContent)).toEqual([
      'Acme (Root)', 'Acme (Intermediate, level 2, parent: Acme)', 'Leaf (Intermediate, level 3)']))
  })
})
