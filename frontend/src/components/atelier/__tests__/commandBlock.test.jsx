/**
 * An exact text to copy (a command, a file, a URL): drawn whole in a `pre` that wraps rather than
 * scrolls or clips, its Copier button named after what it copies, its label shown only when asked.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (k, p) => (p ? `${k} ${JSON.stringify(p)}` : k), i18n: { language: 'en' } }),
}))
const clip = vi.hoisted(() => ({ copy: vi.fn(), isCopied: vi.fn(() => false) }))
vi.mock('../../../hooks/useClipboard', () => ({ useClipboard: () => clip }))
const notify = vi.hoisted(() => ({ showSuccess: vi.fn() }))
const ctx = vi.hoisted(() => ({ provider: true }))
vi.mock('../../../contexts/NotificationContext', () => ({
  useNotification: () => { if (!ctx.provider) throw new Error('no provider'); return notify },
}))

import { CommandBlock } from '../CommandBlock'
import { CommandBlock as Exported } from '..'

const TEXT = 'certbot certonly \\\n  --server https://ucm.example.com/acme/proxy/directory   -d example.com'

beforeEach(() => { vi.clearAllMocks(); ctx.provider = true; clip.isCopied.mockReturnValue(false) })

describe('CommandBlock', () => {
  it('keeps code lines whole in a pre that scrolls in its frame, and wraps a URL when asked', () => {
    const { unmount } = render(<CommandBlock text={TEXT} label="url" wrap testId="url" />)
    expect(screen.getByTestId('url')).toHaveStyle({ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere', minWidth: '0px' })
    unmount()
    render(<CommandBlock text={TEXT} label="certbot" testId="cmd" />)
    const pre = screen.getByTestId('cmd')
    expect(pre.tagName).toBe('PRE')
    expect(pre.textContent).toBe(TEXT)
    expect(pre).toHaveStyle({ whiteSpace: 'pre', overflowX: 'auto', minWidth: '0px' })
    // Set on the element itself: a stylesheet's max-height (a fold) cannot cut the text
    expect(pre.style.maxHeight).toBe('none')
    expect(pre.style.height).toBe('')
    expect(pre.parentElement).toHaveStyle({ minWidth: '0px' })
  })

  it('names its Copy button after what it copies and copies the exact text', async () => {
    clip.copy.mockResolvedValue(true)
    render(<CommandBlock text={TEXT} label="certbot" />)
    const button = screen.getByRole('button', { name: 'protocols.copyValue {"name":"certbot"}' })
    expect(button).toHaveTextContent('common.copy')
    fireEvent.click(button)
    expect(clip.copy).toHaveBeenCalledWith(TEXT)
    await waitFor(() => expect(notify.showSuccess).toHaveBeenCalledWith('common.copied'))
  })

  it('announces no copy the clipboard refused', async () => {
    clip.copy.mockResolvedValue(false)
    render(<CommandBlock text="x" label="x" />)
    fireEvent.click(screen.getByRole('button', { name: /protocols\.copyValue/ }))
    await waitFor(() => expect(clip.copy).toHaveBeenCalled())
    expect(notify.showSuccess).not.toHaveBeenCalled()
  })

  it('says Copied on its button when no notification can say it', () => {
    ctx.provider = false
    clip.isCopied.mockReturnValue(true)
    render(<CommandBlock text={TEXT} label="certbot" />)
    expect(screen.getByRole('button', { name: /protocols\.copyValue/ })).toHaveTextContent('common.copied')
    ctx.provider = true
  })

  it('keeps Copier on its button when a notification says it', () => {
    clip.isCopied.mockReturnValue(true)
    render(<CommandBlock text={TEXT} label="certbot" />)
    expect(screen.getByRole('button', { name: /protocols\.copyValue/ })).toHaveTextContent('common.copy')
  })

  it('shows its label only when asked', () => {
    const { unmount } = render(<CommandBlock text="x" label="~/.acme.sh/dnsapi/dns_ucmproxy.sh" />)
    expect(screen.queryByText('~/.acme.sh/dnsapi/dns_ucmproxy.sh')).toBeNull()
    unmount()
    render(<CommandBlock text="x" label="~/.acme.sh/dnsapi/dns_ucmproxy.sh" showLabel />)
    expect(screen.getByText('~/.acme.sh/dnsapi/dns_ucmproxy.sh')).toBeInTheDocument()
  })

  it('is exported from the atelier index', () => {
    expect(Exported).toBe(CommandBlock)
  })
})
