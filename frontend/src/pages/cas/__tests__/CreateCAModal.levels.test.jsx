/** CreateCAModal: the parent list tells a root from its intermediates, even under one name (#492). */
import { it, expect, vi } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { levelT } from '../../../lib/__tests__/enLevelT'

vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: levelT }) }))
vi.mock('../../../services', () => ({
  casService: { create: vi.fn() },
  hsmService: { getProviders: vi.fn().mockResolvedValue({ data: [] }), getSigningKeys: vi.fn() },
}))
vi.mock('../../../contexts', () => ({ useNotification: () => ({ showSuccess: vi.fn(), showError: vi.fn() }) }))
vi.mock('../../../hooks', () => ({ useWebSocket: () => ({ muteToasts: vi.fn() }) }))
vi.mock('../../../lib/utils', () => ({
  extractData: (r) => r?.data ?? r,
  cn: (...a) => a.filter(Boolean).join(' '),
  downloadBlob: vi.fn(),
}))
vi.mock('../../../components', () => ({
  Modal: ({ open, children }) => (open ? <div>{children}</div> : null),
  Button: ({ children, ...props }) => <button {...props}>{children}</button>,
  Input: ({ label, ...props }) => <input aria-label={label || props.name} {...props} />,
}))

import { CreateCAModal } from '../CreateCAModal'

const key = { has_private_key: true }
const CAS = [
  { id: 1, refid: 'r', name: 'Acme', is_root: true, type: 'root', ...key },
  { id: 2, refid: 'm', name: 'Acme', is_root: false, type: 'intermediate', parent_id: 1, ...key },
  { id: 3, refid: 'l', name: 'Leaf', is_root: false, type: 'intermediate', parent_id: 2, ...key },
]

it('labels the parent options with their level and the parent of a same-named CA', () => {
  render(<CreateCAModal open onClose={vi.fn()} cas={CAS} onSuccess={vi.fn()} />)
  fireEvent.change(screen.getByLabelText('common.type'), { target: { value: 'intermediate' } })
  const texts = [...screen.getByLabelText('cas.parentCA').querySelectorAll('option')].map((o) => o.textContent)
  expect(texts).toContain('Acme (Root)')
  expect(texts).toContain('Acme (Intermediate, level 1, parent: Acme)')
  expect(texts).toContain('Leaf (Intermediate, level 2)')
})
