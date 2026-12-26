import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, screen } from '@testing-library/react'

vi.mock('../../TemplatesPage', () => { throw new Error('404') })
vi.mock('../../../services', () => ({ templatesService: { getAll: async () => ({ data: [] }) } }))
vi.mock('../../../contexts', () => ({ useNotification: () => ({ showSuccess: vi.fn(), showError: vi.fn() }) }))

import { TemplateFromCertificateModal } from '../TemplateFromCertificateModal'

afterEach(() => vi.restoreAllMocks())

describe('the template dialog whose editor does not load', () => {
  it('says so in the dialog, with a retry, and leaves the page under it', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => {})
    render(<><p>the page</p><TemplateFromCertificateModal certificate={{ cn: 'a.example.com' }} onClose={() => {}} /></>)
    const alert = await screen.findByRole('alert')
    expect(alert.querySelector('button')).not.toBeNull()
    expect(screen.getByText('the page')).toBeInTheDocument()
  })
})
