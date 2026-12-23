/** An archive is one file of the import (#502): taken by its content, listed with its size, sent whole as an `archive` part the server opens, with a password for what it holds. */
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { strToU8, zipSync } from 'fflate'

const notify = vi.hoisted(() => ({ showSuccess: vi.fn(), showError: vi.fn() }))
const post = vi.hoisted(() => vi.fn())
vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key, values) => (values?.name ? `${key}:${values.name}` : key) }),
  initReactI18next: { type: '3rdParty', init: () => {} },
  Trans: ({ children }) => children,
}))
vi.mock('../../contexts/NotificationContext', () => ({ useNotification: () => notify }))
vi.mock('../../services', () => ({ apiClient: { post } }))

import { SmartImportModal } from '../SmartImport'

const PEM = '-----BEGIN CERTIFICATE-----\nMIIBAAAA\n-----END CERTIFICATE-----\n'
const GZIP = new Uint8Array([0x1f, 0x8b, 8, 0, 0, 0, 0, 0, 0, 3])
// Stored: its PEM is readable in the archive's own bytes
const ZIP = zipSync({ 'certs/a.pem': strToU8(PEM) }, { level: 0 })
const b64 = (bytes) => btoa(String.fromCharCode(...bytes))
const fileOf = (bytes, name) => {
  const f = new File([bytes], name)
  f.arrayBuffer = async () => bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength)
  return f
}
const open = () => {
  render(<SmartImportModal isOpen onClose={vi.fn()} />)
  return screen.getByTestId('smart-import-dialog')
}
const drop = (dialog, ...files) =>
  fireEvent.drop(dialog.querySelector('.drop-zone').closest('.field'), { dataTransfer: { types: ['Files'], files } })
const analyze = (dialog) => fireEvent.click(within(dialog).getByRole('button', { name: 'import.analyze' }))

describe('SmartImport archives', () => {
  beforeEach(() => {
    post.mockReset()
    notify.showError.mockReset()
    post.mockResolvedValue({ data: { objects: [{ type: 'certificate', index: 0, subject: 'CN=a' }], chains: [], matching: {}, validation: { errors: [], warnings: [], infos: [] } } })
  })

  it('offers the archives in the file chooser', () => {
    const accept = open().querySelector('input[type="file"]').accept.split(',')
    expect(accept).toEqual(expect.arrayContaining(['.pem', '.p12', '.zip', '.tar', '.tar.gz', '.tgz']))
  })

  it('lists an archive as one file and sends it whole to the analysis, then to the import', async () => {
    const dialog = open()
    drop(dialog, fileOf(ZIP, 'certs.zip'), fileOf(GZIP, 'backup.TAR.GZ'), fileOf(strToU8(PEM), 'b.pem'))
    await within(dialog).findByText('backup.TAR.GZ')
    expect(within(dialog).getByText(`ZIP · ${(ZIP.length / 1024).toFixed(1)} KB`)).toBeTruthy()
    expect(within(dialog).getByText('TAR.GZ · 0.0 KB')).toBeTruthy()
    analyze(dialog)
    fireEvent.click(await within(dialog).findByRole('button', { name: 'import.importObjects' }))
    await waitFor(() => expect(post).toHaveBeenCalledTimes(2))
    const parts = [
      { name: 'certs.zip', archive: b64(ZIP) },
      { name: 'backup.TAR.GZ', archive: b64(GZIP) },
      { name: 'b.pem', content: PEM },
    ]
    expect(post.mock.calls.map(([url, body]) => [url, body.parts])).toEqual([['/import/analyze', parts], ['/import/execute', parts]])
    expect(notify.showError).not.toHaveBeenCalled()
  })

  it('asks a password for what the archive holds', async () => {
    const dialog = open()
    drop(dialog, fileOf(ZIP, 'certs.zip'))
    fireEvent.change(await within(dialog).findByLabelText(/import\.filePasswordFor:certs\.zip/), { target: { value: 'pw' } })
    expect(within(dialog).getByText('import.archivePasswordHint')).toBeTruthy()
    analyze(dialog)
    await waitFor(() => expect(post).toHaveBeenCalled())
    expect(post.mock.calls[0][1]).toMatchObject({ password: 'pw', file_passwords: { 0: 'pw' } })
  })

  it('takes an archive by its content whatever its name, and refuses a name its content denies', async () => {
    const dialog = open()
    drop(dialog, fileOf(ZIP, 'renamed.pem'), fileOf(strToU8(PEM), 'fake.zip'), fileOf(strToU8('note'), 'note.tar.gz'))
    await within(dialog).findByText('renamed.pem')
    await waitFor(() => expect(notify.showError).toHaveBeenCalledTimes(2))
    expect(notify.showError).toHaveBeenCalledWith('import.notAnArchive:fake.zip')
    expect(notify.showError).toHaveBeenCalledWith('import.notAnArchive:note.tar.gz')
    analyze(dialog)
    await waitFor(() => expect(post).toHaveBeenCalled())
    expect(post.mock.calls[0][1].parts).toEqual([{ name: 'renamed.pem', archive: b64(ZIP) }])
  })

  it('refuses by name the formats it does not open', async () => {
    const dialog = open()
    drop(dialog, ...['a.rar', 'a.7z', 'a.tar.bz2', 'a.tar.xz', 'a.pem.gz'].map((n) => fileOf(GZIP, n)))
    await waitFor(() => expect(notify.showError).toHaveBeenCalledTimes(5))
    expect(notify.showError).toHaveBeenCalledWith('import.unsupportedFormat:a.pem.gz')
    expect(within(dialog).getByRole('button', { name: 'import.analyze' })).toBeDisabled()
  })
})
