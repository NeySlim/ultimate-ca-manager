/**
 * Scheduler table in the interface language: intervals, last and next runs in the compact
 * relative form (minutes under an hour), task names translated, the server's label kept
 * for a task the interface does not know.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render as rtlRender, screen, within, fireEvent } from '@testing-library/react'
import { MemoryRouter, useLocation } from 'react-router'
// The lists keep their sort in the address
const render = (ui, options) => rtlRender(ui, { wrapper: MemoryRouter, ...options })

const KNOWN = new Set(['scheduler.tasks.scheduled_backup'])
const { notify, api, i18n } = vi.hoisted(() => ({
  notify: { showSuccess: vi.fn(), showInfo: vi.fn(), showError: vi.fn() },
  api: { getSchedulerTasks: vi.fn(), runSchedulerTask: vi.fn() },
  i18n: {
    t: (key, opts) => (key.startsWith('scheduler.tasks.') && !KNOWN.has(key) ? key
      : key === 'scheduler.skipReasons.notConfigured' ? 'tr(notConfigured)'
      : opts?.reason !== undefined ? `${key}:${opts.reason}`
      : opts?.count !== undefined ? `${key}:${opts.count}` : key.startsWith('scheduler.tasks.') ? `tr(${key})` : key),
    i18n: { language: 'fr' },
  },
}))
vi.mock('react-i18next', () => ({ useTranslation: () => i18n }))
const size = vi.hoisted(() => ({ isMobile: false }))
vi.mock('../../../contexts/MobileContext', () => ({ useMobile: () => ({ isMobile: size.isMobile }) }))
vi.mock('../../../contexts', () => ({ useNotification: () => notify }))
vi.mock('../../../services', () => ({ systemService: api }))
vi.mock('../../../components', () => ({
  Button: ({ children, ...props }) => <button {...props}>{children}</button>,
  Badge: ({ children }) => <span>{children}</span>,
}))

import SchedulerSection from '../SchedulerSection'
import { blockedWhileSuspended } from '../../../components/shell/__tests__/writeGuardProbe'

const NOW = new Date('2026-11-20T12:00:00Z')
const at = (ms) => new Date(NOW.getTime() + ms).toISOString()

beforeEach(() => {
  size.isMobile = false
  vi.useFakeTimers({ now: NOW, toFake: ['Date'] })
  api.getSchedulerTasks.mockResolvedValue({ data: { tasks: [
    { name: 'scheduled_backup', label: 'Scheduled backups', interval: 21600, last_run: at(-56 * 60000), next_run: at(5 * 3600000), last_duration_ms: 1.4, run_count: 3 },
    { name: 'brand_new_task', label: 'Brand new task', interval: 86400, last_run: at(-13 * 3600000), next_run: at(-30000), run_count: 1 },
  ], total: 2, warnings: 0 } })
})
afterEach(() => vi.useRealTimers())

describe('SchedulerSection words', () => {
  it('words intervals and runs through the translations, minutes under an hour', async () => {
    render(<SchedulerSection hasPermission={() => false} />)
    const backup = (await screen.findByText('tr(scheduler.tasks.scheduled_backup)')).closest('tr')
    const cells = within(backup).getAllByRole('cell').map((c) => c.textContent)
    // After the task, its last result and its state: interval, last run, next run, duration
    expect(cells.slice(3, 7)).toEqual(['scheduler.interval.everyHours:6', 'time.compact.minutesAgo:56', 'time.compact.inHours:5', '1,4 ms'])
    const other = screen.getByText('Brand new task').closest('tr')
    const more = within(other).getAllByRole('cell').map((c) => c.textContent)
    // A next run already due is imminent, not « a minute ago »
    expect(more.slice(3, 6)).toEqual(['scheduler.interval.daily', 'time.compact.hoursAgo:13', 'scheduler.imminent'])
  })

  it('words a skip reason a task gives as an English sentence', async () => {
    api.getSchedulerTasks.mockResolvedValue({ data: { tasks: [
      { name: 'ad_health', label: 'AD health', interval: 3600, last_run: at(-60000), next_run: at(3600000),
        last_status: 'skipped', last_reason: 'not configured or disabled', run_count: 1 },
    ], total: 1, warnings: 0 } })
    render(<SchedulerSection hasPermission={() => false} />)
    expect(await screen.findByText('scheduler.skipped:tr(notConfigured)')).toBeInTheDocument()
    expect(screen.queryByText(/not configured or disabled/)).toBeNull()
  })
})

describe('SchedulerSection column widths', () => {
  it('sizes the task, state, schedule, run, duration, count and action columns to their content; the last result takes the rest', async () => {
    render(<SchedulerSection hasPermission={() => true} />)
    const row = (await screen.findByText('tr(scheduler.tasks.scheduled_backup)')).closest('tr')
    const table = row.closest('table')
    // The mockup's module table: a fitted column is marked on its header (adjust.css), the free text grows
    expect(table).toHaveClass('module-table')
    expect([...table.querySelectorAll('thead th')].map((th) => th.classList.contains('fit'))).toEqual([true, false, true, true, true, true, true, true, true, true])
    expect(row.children[1]).toHaveClass('description-cell')
    // The task names its row on one line and opens its inspector, its whole name in a title
    const name = row.children[0].querySelector('.entity-name')
    expect(name.tagName).toBe('BUTTON')
    expect(name.querySelector('.entity-label')).toHaveAttribute('title', 'tr(scheduler.tasks.scheduled_backup)')
  })

  it('says the state of the last run in words, beside its colour', async () => {
    api.getSchedulerTasks.mockResolvedValue({ data: { tasks: [
      { name: 'a', label: 'A', interval: 60, last_status: 'skipped', last_reason: 'not configured or disabled', run_count: 1 },
      { name: 'b', label: 'B', interval: 60, last_error: 'boom', run_count: 1 },
      { name: 'c', label: 'C', interval: 60, last_run: at(-60000), run_count: 1 },
      { name: 'd', label: 'D', interval: 60, run_count: 0 },
    ], total: 4, warnings: 1 } })
    render(<SchedulerSection hasPermission={() => false} />)
    const state = async (name) => within((await screen.findByText(name)).closest('tr')).getByText(/scheduler\.status/).closest('.badge')
    expect(await state('A')).toHaveClass('muted')
    expect(await state('B')).toHaveClass('warn')
    expect(await state('C')).toHaveClass('good')
    // Never run: neither a success nor a failure to report
    expect(await state('D')).toHaveClass('muted')
    expect(await state('D')).toHaveTextContent('scheduler.statusNever')
    expect(screen.getByText('boom')).toHaveClass('mono')
    expect(screen.getByText('scheduler.warningsCount:1').closest('legend')).not.toBeNull()
  })
})

describe('SchedulerSection sort', () => {
  it('opens by task name, sorts every column from its header, the order in the address under its own scope', async () => {
    const at = { search: '' }
    function Where() { at.search = useLocation().search; return null }
    render(<><SchedulerSection hasPermission={() => true} /><Where /></>)
    await screen.findByText('Brand new task')
    const names = () => [...document.querySelectorAll('tbody tr .entity-label')].map((n) => n.textContent)
    expect(screen.getByRole('columnheader', { name: 'scheduler.colTask' })).toHaveAttribute('aria-sort', 'ascending')
    expect(names()).toEqual(['Brand new task', 'tr(scheduler.tasks.scheduled_backup)'])
    const sortable = screen.getAllByRole('columnheader').filter((h) => h.querySelector('button[data-sort]')).map((h) => h.textContent)
    expect(sortable).toEqual(['scheduler.colTask', 'scheduler.colNote', 'atelier.state', 'scheduler.colSchedule', 'scheduler.colLastRun',
      'scheduler.colNextRun', 'scheduler.colDuration', 'scheduler.colRuns'])
    fireEvent.click(screen.getByRole('button', { name: 'scheduler.colRuns' }))
    expect(names()).toEqual(['Brand new task', 'tr(scheduler.tasks.scheduled_backup)'])
    fireEvent.click(screen.getByRole('button', { name: 'scheduler.colRuns' }))
    expect(names()).toEqual(['tr(scheduler.tasks.scheduled_backup)', 'Brand new task'])
    expect(at.search).toBe('?tasks-sort=runs&tasks-order=desc')
  })

  it('reads its order back from the address', async () => {
    render(<SchedulerSection hasPermission={() => true} />, { wrapper: ({ children }) => <MemoryRouter initialEntries={['/settings?tasks-sort=next&tasks-order=asc']}>{children}</MemoryRouter> })
    await screen.findByText('Brand new task')
    expect(screen.getByRole('columnheader', { name: 'scheduler.colNextRun' })).toHaveAttribute('aria-sort', 'ascending')
    expect([...document.querySelectorAll('tbody tr .entity-label')].map((n) => n.textContent)).toEqual(['Brand new task', 'tr(scheduler.tasks.scheduled_backup)'])
  })
})

describe('SchedulerSection on a phone', () => {
  it('draws each task as a card, its facts named, its state and run button on the card', async () => {
    size.isMobile = true
    render(<SchedulerSection hasPermission={() => true} />)
    const card = (await screen.findByText('tr(scheduler.tasks.scheduled_backup)')).closest('.mobile-record')
    expect(card).not.toBeNull()
    expect(document.querySelector('table')).toBeNull()
    // A task opens its inspector from its record; its facts named as every list's
    expect(within(card).getByText('tr(scheduler.tasks.scheduled_backup)').tagName).toBe('BUTTON')
    expect(card).toHaveClass('opens')
    expect([...card.querySelectorAll('.row-meta .fact-label')].map((l) => l.textContent))
      .toEqual(['scheduler.colNextRun', 'scheduler.colLastRun', 'scheduler.colSchedule'])
    expect(card.textContent).toContain('time.compact.minutesAgo:56')
    expect(within(card).getByText('scheduler.statusOk')).toBeInTheDocument()
    expect(within(card).getByRole('button', { name: /scheduler.runNow/ })).toBeEnabled()
  })
})

describe('SchedulerSection write guard', () => {
  it('suspends Run with the other writes', async () => {
    render(<SchedulerSection hasPermission={() => true} />)
    const row = (await screen.findByText('tr(scheduler.tasks.scheduled_backup)')).closest('tr')
    expect(blockedWhileSuspended(within(row).getByRole('button', { name: /scheduler.runNow/ }))).toBe(true)
  })
})
