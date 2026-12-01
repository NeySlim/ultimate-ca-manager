/**
 * A request in its detached window: the heading carries the post-quantum chip of an ML-DSA request
 * next to its state, as the dock's does, and none for a classical key.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen } from '@testing-library/react'

vi.mock('react-i18next', async () => {
  const { enI18n } = await import('../../test/enT')
  return { useTranslation: () => enI18n, Trans: ({ children }) => children, initReactI18next: { type: '3rdParty', init: () => {} } }
})
vi.mock('../certificates/inspector/PemPanel', () => ({ PemPanel: () => <pre data-testid="pem" /> }))
const mocks = vi.hoisted(() => ({ getById: vi.fn() }))
vi.mock('../../services', () => ({ csrsService: { getById: mocks.getById } }))

import en from '../../i18n/locales/en.json'
import { apiContract } from '../../test/apiContract'
import CsrFloat from '../csrs/CsrFloat'

const heading = async () => (await screen.findByRole('heading', { level: 2 })).closest('header') || document.body

describe('CsrFloat', () => {
  beforeEach(() => mocks.getById.mockReset())

  it('shows the post-quantum chip of an ML-DSA request beside its state', async () => {
    mocks.getById.mockResolvedValue({ data: apiContract('csrs_detail_pq') })
    render(<CsrFloat ids={[apiContract('csrs_detail_pq').id]} idPrefix="float" />)
    const chip = await screen.findByTestId('post-quantum-badge')
    expect(chip).toHaveTextContent(en.common.postQuantum)
    expect((await heading()).contains(chip)).toBe(true)
    expect(screen.getAllByText(en.csrs.states.pending).length).toBeGreaterThan(0)
  })

  it('shows no chip for a classical key', async () => {
    mocks.getById.mockResolvedValue({ data: apiContract('csrs_detail') })
    render(<CsrFloat ids={[apiContract('csrs_detail').id]} idPrefix="float" />)
    await screen.findAllByText(en.csrs.states.pending)
    expect(screen.queryByTestId('post-quantum-badge')).toBeNull()
  })
})
