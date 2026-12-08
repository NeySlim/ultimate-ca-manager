/** Deleting a CA with what it issued (#490): the option, the typed name, the refusals with their reason. */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'

const mocks = vi.hoisted(() => ({ deleteTree: vi.fn() }))

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key, vars) => (vars ? `${key} ${JSON.stringify(vars)}` : key) }),
}))
vi.mock('../../../services', () => ({ casService: { deleteTree: mocks.deleteTree } }))

import { DeleteCATreeDialog } from '../DeleteCATreeDialog'

const CA = { id: 7, common_name: 'Lab Root' }
const TREE = { id: 7, name: 'Lab Root', cas: 3, sub_cas: 2, certificates: 5, blockers: [], can_delete: true }
const SCEP = { ca_id: 9, ca_name: 'Lab Leaf', reason: 'binding', names: ['wifi'],
  message: 'Cannot delete CA: 1 SCEP profile(s) issue from it. Rebind or delete them first.' }

const submit = () => screen.getByTestId('ca-delete-tree-submit')
const tick = () => fireEvent.click(screen.getByTestId('ca-delete-tree-option'))
const type = (value) => fireEvent.change(screen.getByTestId('ca-delete-tree-name'), { target: { value } })

describe('DeleteCATreeDialog', () => {
  beforeEach(() => vi.clearAllMocks())

  it('shows the counts, and deletes nothing until the option is ticked and the name typed', async () => {
    mocks.deleteTree.mockResolvedValue({ data: { deleted: { cas: 3, sub_cas: 2, certificates: 5 } } })
    const onDeleted = vi.fn()
    render(<DeleteCATreeDialog ca={CA} tree={TREE} onClose={vi.fn()} onDeleted={onDeleted} />)
    expect(screen.getByTestId('ca-delete-tree-counts').textContent).toBe('cas.deleteTree.counts {"subCas":2,"certificates":5}')
    expect(submit()).toBeDisabled()
    expect(screen.queryByTestId('ca-delete-tree-name')).toBeNull()
    tick()
    expect(screen.getByTestId('ca-delete-tree-stops').textContent).toBe('cas.deleteTree.stops')
    type('Lab Roo')
    expect(submit()).toBeDisabled()
    type('Lab Root')
    expect(submit()).not.toBeDisabled()
    fireEvent.click(submit())
    await waitFor(() => expect(mocks.deleteTree).toHaveBeenCalledWith(7, 'Lab Root'))
    expect(onDeleted).toHaveBeenCalledWith({ cas: 3, sub_cas: 2, certificates: 5 })
  })

  it('lists the refusals the preview knows and keeps the button off', () => {
    const OUT = { ca_id: 8, ca_name: 'CA #8', reason: 'out_of_scope', message: 'Outside your scope', names: [] }
    render(<DeleteCATreeDialog ca={CA} tree={{ ...TREE, blockers: [SCEP, OUT], can_delete: false }} onClose={vi.fn()} />)
    tick()
    const items = [...screen.getByTestId('ca-delete-tree-refusals').querySelectorAll('li')].map((li) => li.textContent)
    expect(items).toEqual([`Lab Leaf: ${SCEP.message} (wifi)`, 'CA #8: cas.deleteTree.outOfScope'])
    expect(screen.getByTestId('ca-delete-tree-name')).toBeDisabled()
    expect(submit()).toBeDisabled()
  })

  it('shows a refusal the server answers, with its reason, and stays open', async () => {
    mocks.deleteTree.mockRejectedValue(Object.assign(new Error('refused'), { status: 409, data: { details: { blockers: [SCEP] } } }))
    const onDeleted = vi.fn()
    render(<DeleteCATreeDialog ca={CA} tree={TREE} onClose={vi.fn()} onDeleted={onDeleted} />)
    tick()
    type('Lab Root')
    fireEvent.click(submit())
    expect(await screen.findByTestId('ca-delete-tree-refusals')).toHaveTextContent(`Lab Leaf: ${SCEP.message} (wifi)`)
    expect(onDeleted).not.toHaveBeenCalled()
    expect(submit()).toBeDisabled()
  })
})
