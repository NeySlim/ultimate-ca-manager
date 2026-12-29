/**
 * What the upload of an external CRL says reaches the screen: with the real NotificationProvider, a
 * warning never takes the place of another raised by the same sending.
 */
import { useState } from 'react'
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'

vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (key) => key, i18n: { language: 'en' } }), initReactI18next: { type: '3rdParty', init: () => {} } }))
const uploadCrl = vi.hoisted(() => vi.fn())
vi.mock('../../../services', () => ({ casService: { uploadCrl: (...a) => uploadCrl(...a) } }))
vi.mock('../../../contexts', async () => ({ useNotification: (await import('../../../contexts/NotificationContext')).useNotification }))

import { NotificationProvider } from '../../../contexts/NotificationContext'
import { UploadCRLModal } from '../UploadCRLModal'

const INCOMPLETE = 'cas.crlInstalledIncomplete'
const UNREADABLE = 'cas.crlInstalledUnreadable'
const missing = { count: 1, fingerprint: 'f1', items: [{ kind: 'certificate', id: 1, name: 'host-1', serial_number: '01', revoked_at: null, reason: 'keyCompromise' }] }

function Page() {
  const [open, setOpen] = useState(true)
  return <UploadCRLModal open={open} ca={{ id: 4, descr: 'Offline root' }} onClose={() => setOpen(false)} />
}

beforeAll(() => {
  global.ResizeObserver = class ResizeObserver { observe() {} unobserve() {} disconnect() {} }
})
beforeEach(() => { vi.useFakeTimers({ shouldAdvanceTime: true }); uploadCrl.mockReset() })
afterEach(() => { cleanup(); vi.useRealTimers() })

const wait = (ms) => act(async () => { await vi.advanceTimersByTimeAsync(ms) })

// Every message shown from the answer on, until the line is empty
async function read() {
  const seen = []
  for (let i = 0; i < 60; i++) {
    const texts = [document.getElementById('toast'), ...document.querySelectorAll('.dialog-notice')].map((node) => node?.textContent || '')
    for (const text of texts) if (text && !seen.includes(text)) seen.push(text)
    await wait(250)
  }
  return seen
}

async function send() {
  render(<NotificationProvider><Page /></NotificationProvider>)
  const field = screen.getByLabelText('cas.uploadCrlPaste')
  fireEvent.change(field, { target: { value: 'PEM' } })
  await act(async () => { fireEvent.submit(field.closest('form')) })
}

async function installAnyway(data) {
  uploadCrl.mockRejectedValueOnce(Object.assign(new Error('lacks'), { status: 409, data: { details: { missing_revocations: missing } } }))
  await send()
  uploadCrl.mockResolvedValueOnce({ data })
  await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'cas.crlInstallAnyway' })) })
  expect(uploadCrl).toHaveBeenCalledTimes(2)
  expect(screen.queryByRole('dialog')).toBeNull()
  return read()
}

describe('the messages of an uploaded CRL', () => {
  it('says both that it lacks a revocation and that an earlier one was unreadable', async () => {
    const seen = await installAnyway({ missing_count: 1, unreadable_crls: 1 })
    expect(seen).toEqual([`${INCOMPLETE} ${UNREADABLE}`])
  })

  it('says only that it lacks a revocation', async () => {
    expect(await installAnyway({ missing_count: 1, unreadable_crls: 0 })).toEqual([INCOMPLETE])
  })

  it('says the success and the unreadable CRL in two messages', async () => {
    uploadCrl.mockResolvedValueOnce({ data: { unreadable_crls: 1 } })
    await send()
    const seen = await read()
    expect([...seen].sort()).toEqual(['cas.crlInstalled', UNREADABLE])
  })
})
