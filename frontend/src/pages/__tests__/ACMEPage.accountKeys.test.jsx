/** The form of a new account on the ACME server offers the keys the server's settings name. */
import { act, fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { beforeEach, expect, it, vi } from 'vitest'

vi.mock('react-i18next', () => { const t = (key) => key; return { useTranslation: () => ({ t, i18n: { language: 'en' } }), initReactI18next: { type: '3rdParty', init: vi.fn() } } })
vi.mock('../../contexts', () => { const all = { showSuccess: vi.fn(), showError: vi.fn(), showWarning: vi.fn(), showConfirm: vi.fn() }; return { useNotification: () => all, useMobile: () => ({ isMobile: false }) } })
vi.mock('../../hooks', () => { const yes = () => true; return { usePermission: () => ({ canWrite: yes, canDelete: yes, hasPermission: yes }), useClipboard: () => ({ copy: vi.fn() }) } })
const acmeService = vi.hoisted(() => ({}))
vi.mock('../../services', () => ({ acmeService }))

import ACMEPage from '../ACMEPage'

beforeEach(() => {
  const ok = (data) => vi.fn().mockResolvedValue({ data, meta: { total: 0 } })
  Object.assign(acmeService, {
    getSettings: ok({ enabled: true, signing_ca: { id: 1, name: 'CA' }, account_key_types: ['EC-P256', 'ML-DSA-87'] }), getStats: ok({}), getAccounts: ok([]),
  })
})

it('offers them', async () => {
  await act(async () => { render(<MemoryRouter initialEntries={['/acme']}><ACMEPage /></MemoryRouter>) })
  await act(async () => { fireEvent.click(document.getElementById('acme-new-account')) })
  expect([...screen.getByLabelText('common.keyType').options].map((o) => o.value)).toEqual(['EC-P256', 'ML-DSA-87'])
})
