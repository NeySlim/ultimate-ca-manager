/**
 * The picker shows the answer to its latest request: the unfiltered list asked on opening,
 * slower on a large database, must not replace the results of the search typed meanwhile.
 */
import { describe, it, expect, vi } from 'vitest'
import { act, fireEvent, render, screen } from '@testing-library/react'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key) => key }),
}))

const getAll = vi.fn()
vi.mock('../../services', () => ({
  certificatesService: { getAll: (...a) => getAll(...a) },
}))

import CertificatePickerModal from '../CertificatePickerModal'

const cert = (id, cn) => ({ id, common_name: cn, descr: '', has_private_key: true, valid_to: '2099-01-01T00:00:00Z', status: 'valid' })

describe('CertificatePickerModal stale answers', () => {
  it('keeps the search results when the opening list arrives after them', async () => {
    const answers = []
    getAll.mockImplementation(() => new Promise((resolve) => answers.push(resolve)))
    render(<CertificatePickerModal isOpen onClose={vi.fn()} onSelect={vi.fn()} />)
    fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'wanted' } })
    expect(answers).toHaveLength(2)
    await act(async () => answers[1]({ data: [cert(2, 'wanted.example.com')], meta: { total: 1 } }))
    await act(async () => answers[0]({ data: [cert(1, 'other.example.com')], meta: { total: 900 } }))
    expect(screen.getByText('wanted.example.com')).toBeInTheDocument()
    expect(screen.queryByText('other.example.com')).not.toBeInTheDocument()
  })

  it('stays loading while the latest request is in flight, whatever an earlier one does', async () => {
    const answers = []
    getAll.mockImplementation(() => new Promise((resolve) => answers.push(resolve)))
    render(<CertificatePickerModal isOpen onClose={vi.fn()} onSelect={vi.fn()} />)
    fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'wanted' } })
    const loadingText = screen.getByRole('status').textContent
    await act(async () => answers[0]({ data: [cert(1, 'other.example.com')], meta: { total: 900 } }))
    expect(screen.getByRole('status').textContent).toBe(loadingText)
    expect(screen.queryByText('other.example.com')).not.toBeInTheDocument()
  })

  it('keeps the search results when an earlier request fails after them', async () => {
    const calls = []
    getAll.mockImplementation(() => new Promise((resolve, reject) => calls.push({ resolve, reject })))
    render(<CertificatePickerModal isOpen onClose={vi.fn()} onSelect={vi.fn()} />)
    fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'wanted' } })
    await act(async () => calls[1].resolve({ data: [cert(2, 'wanted.example.com')], meta: { total: 1 } }))
    await act(async () => calls[0].reject(new Error('slow and failed')))
    expect(screen.getByText('wanted.example.com')).toBeInTheDocument()
  })
})
