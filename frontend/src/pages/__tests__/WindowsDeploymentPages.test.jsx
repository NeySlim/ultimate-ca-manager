/**
 * Windows and Deployment: pages of their own, in tabs kept in the address, each tab reading what it shows;
 * the deliveries of every target, the failed ones first to act on.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter, useLocation } from 'react-router'

const granted = vi.hoisted(() => ({ list: ['*'] }))
const can = vi.hoisted(() => (p) => granted.list.includes('*') || granted.list.includes(p))
vi.mock('../../hooks/usePermission', () => ({
  usePermission: () => ({
    hasPermission: can, canRead: () => true, canWrite: () => can('write:settings'), canDelete: () => true, isAdmin: () => true, permissions: granted.list,
  }),
}))
vi.mock('../settings/XcepWstepSection', () => ({ default: () => <p>enrollment-body</p> }))
vi.mock('../settings/AdConnectorSection', () => ({ default: () => <p>directory-body</p> }))
vi.mock('../settings/DeploySection', () => ({ default: () => <p>targets-body</p> }))

import { notificationSpies } from './pageRenderingSetup.jsx'
import WindowsPage from '../WindowsPage'
import DeploymentPage from '../DeploymentPage'
import { deployService, mscaService } from '../../services'
import { settingsService } from '../../services/settings.service'

const at = { url: '' }
const Where = () => { const l = useLocation(); at.url = l.pathname + l.search; return null }
const open = (Page, url) => render(<MemoryRouter initialEntries={[url]}><Page /><Where /></MemoryRouter>)
const tab = (name) => screen.getByRole('tab', { name })

const DELIVERIES = [
  { id: 1, object_type: 'certificate', object_name: 'web.example.test', target_name: 'proxy-1', status: 'delivered', created_at: '2026-11-20T08:00:00Z', delivered_at: '2026-11-20T08:01:00Z' },
  { id: 2, object_type: 'certificate', object_name: 'api.example.test', target_name: 'proxy-1', status: 'failed', last_error: 'connection refused', created_at: '2026-11-19T08:00:00Z' },
  { id: 3, object_type: 'certificate', object_name: null, target_name: 'proxy-2', status: 'pending', created_at: '2026-11-18T08:00:00Z' },
]
const AR = { enabled: true, days_before_expiry: 30, renewal_sources: ['acme'], notify_on_renewal: true, notify_on_failure: true, notify_emails: [], min_lifetime_seconds: 86400 }

beforeEach(() => {
  deployService.getDeliveries = vi.fn().mockResolvedValue({ data: DELIVERIES })
  deployService.retryDelivery = vi.fn().mockResolvedValue({ data: {} })
  settingsService.getAutoRenewalSettings = vi.fn().mockResolvedValue({ data: AR })
  settingsService.updateAutoRenewalSettings = vi.fn(async (body) => ({ data: body }))
})
afterEach(() => { vi.clearAllMocks(); granted.list = ['*'] })

describe('WindowsPage', () => {
  it('opens on automatic enrollment, a tab writing its address', async () => {
    open(WindowsPage, '/windows')
    expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('common.windows')
    expect(await screen.findByText('enrollment-body')).toBeInTheDocument()
    expect(tab('windows.autoenrollment')).toHaveAttribute('aria-selected', 'true')
    fireEvent.click(tab('settings.tabs.adConnector'))
    expect(await screen.findByText('directory-body')).toBeInTheDocument()
    expect(screen.queryByText('enrollment-body')).toBeNull()
    expect(at.url).toBe('/windows?tab=adConnector')
    fireEvent.click(tab('windows.autoenrollment'))
    expect(at.url).toBe('/windows')
  })

  it('opens the tab of a link', async () => {
    open(WindowsPage, '/windows?tab=microsoftCA')
    expect(tab('settings.tabs.microsoftCA')).toHaveAttribute('aria-selected', 'true')
    expect(await screen.findByText('msca.noConnections')).toBeInTheDocument()
  })
})

describe('the actions of a tab', () => {
  it('stand in the page head once its list holds something, and go with it', async () => {
    mscaService.getAll = vi.fn().mockResolvedValue({ data: [{ id: 1, name: 'ADCS', server: 'ca.example.test', enabled: true }] })
    open(WindowsPage, '/windows?tab=microsoftCA')
    const add = await screen.findByRole('button', { name: 'msca.addConnection' })
    expect(document.querySelector('.page-head .actions')).toContainElement(add)
    fireEvent.click(tab('windows.autoenrollment'))
    await waitFor(() => expect(document.querySelector('.page-head .actions')).toBeEmptyDOMElement())
  })
})

describe('DeploymentPage', () => {
  it('opens on the targets and reads neither the history nor the renewal for them', async () => {
    open(DeploymentPage, '/deployment')
    expect(await screen.findByText('targets-body')).toBeInTheDocument()
    expect(deployService.getDeliveries).not.toHaveBeenCalled()
    expect(settingsService.getAutoRenewalSettings).not.toHaveBeenCalled()
  })

  it('saves the automatic renewal under its own bar, and asks before its tab is left with a change', async () => {
    open(DeploymentPage, '/deployment?tab=renewal')
    const days = await waitFor(() => { const el = document.getElementById('set-ar_days_before_expiry'); expect(el).not.toBeNull(); return el })
    expect(document.getElementById('settings-savebar')).toBeNull()
    fireEvent.change(days, { target: { value: '45' } })
    fireEvent.click(tab('deploy.tabTargets'))
    expect(await screen.findByTestId('leave-form')).toBeInTheDocument()
    expect(at.url).toBe('/deployment?tab=renewal')
    await act(async () => { fireEvent.click(within(screen.getByTestId('leave-form')).getByRole('button', { name: 'settings.leave.save' })) })
    expect(settingsService.updateAutoRenewalSettings).toHaveBeenCalledWith(expect.objectContaining({ days_before_expiry: 45, enabled: true }))
    await waitFor(() => expect(at.url).toBe('/deployment'))
  })

  it('keeps what is typed while a save runs, still to save', async () => {
    let stored
    settingsService.updateAutoRenewalSettings = vi.fn(() => new Promise((resolve) => { stored = resolve }))
    open(DeploymentPage, '/deployment?tab=renewal')
    const days = await waitFor(() => { const el = document.getElementById('set-ar_days_before_expiry'); expect(el).not.toBeNull(); return el })
    fireEvent.change(days, { target: { value: '45' } })
    fireEvent.click(document.getElementById('settings-save'))
    fireEvent.change(days, { target: { value: '60' } })
    await act(async () => stored({ data: { ...AR, days_before_expiry: 45 } }))
    expect(days).toHaveValue('60')
    expect(document.getElementById('settings-savebar')).not.toBeNull()
  })

  it('lists the deliveries, newest first, the cause of a failure and the way to send it again', async () => {
    open(DeploymentPage, '/deployment?tab=history')
    const row = (await screen.findByText('api.example.test')).closest('tr')
    expect([...document.querySelectorAll('tbody tr .entity-label')].map((n) => n.textContent)).toEqual(['web.example.test', 'api.example.test', 'deploy.history.removed'])
    expect(row).toHaveTextContent('connection refused')
    expect(screen.getAllByRole('button', { name: /^webhooks\.deliveries\.retry/ })).toHaveLength(1)
    const reads = deployService.getDeliveries.mock.calls.length
    await act(async () => { fireEvent.click(within(row).getByRole('button', { name: /^webhooks\.deliveries\.retry/ })) })
    expect(deployService.retryDelivery).toHaveBeenCalledWith(2)
    expect(deployService.getDeliveries).toHaveBeenCalledTimes(reads + 1)
    expect(notificationSpies.showSuccess).toHaveBeenCalledWith('webhooks.deliveries.requeued')
  })

  it('keeps the retry from a reader, says when nothing was sent, and why a read failed', async () => {
    granted.list = ['read:deploy']
    const { unmount } = open(DeploymentPage, '/deployment?tab=history')
    await screen.findByText('api.example.test')
    expect(screen.queryByRole('button', { name: /^webhooks\.deliveries\.retry/ })).toBeNull()
    unmount()
    deployService.getDeliveries.mockResolvedValue({ data: [] })
    const second = open(DeploymentPage, '/deployment?tab=history')
    expect(await screen.findByText('deploy.history.emptyText')).toBeInTheDocument()
    second.unmount()
    deployService.getDeliveries.mockRejectedValue(new Error('down'))
    open(DeploymentPage, '/deployment?tab=history')
    expect(await screen.findByRole('button', { name: 'table.retry' })).toBeInTheDocument()
  })
})
