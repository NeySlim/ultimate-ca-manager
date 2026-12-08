/**
 * The Microsoft AD CS connection is stable: its section header carries no "Experimental" badge.
 */
import { describe, it, expect, vi } from 'vitest'
import { render } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import './pageRenderingSetup.jsx'

import SettingsPage from '../SettingsPage'

vi.mock('../../hooks/usePermission', () => ({
  usePermission: () => ({
    hasPermission: () => true, canRead: () => true, canWrite: () => true, canDelete: () => true,
    isAdmin: () => true, permissions: ['*'],
  }),
}))

describe('Settings page: Microsoft AD CS section', () => {
  it('shows no Experimental badge in its header', () => {
    const { container } = render(<MemoryRouter initialEntries={['/settings']}><SettingsPage /></MemoryRouter>)
    const header = container.querySelector('#set-sec-microsoftCA header')
    expect(header).toBeTruthy()
    expect(header.textContent).not.toContain('common.experimental')
  })
})
