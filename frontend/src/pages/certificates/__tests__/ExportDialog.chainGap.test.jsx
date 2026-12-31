/**
 * The export dialog says BEFORE the download that the chain asked for is incomplete, names the
 * missing CA and where to import it; it stays quiet when the chain is complete or not asked for.
 */
import { fireEvent, render, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const mocks = vi.hoisted(() => ({ cert: vi.fn(), variants: vi.fn(), user: vi.fn() }))
vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key, o) => (o?.name ? `${key}|${o.name}|${o.page}` : key), i18n: { language: 'en' } }),
}))
vi.mock('../../../services', () => ({
  certificatesService: { getById: (...a) => mocks.cert(...a) },
  casService: { getChainVariants: (...a) => mocks.variants(...a) },
  userCertificatesService: { getById: (...a) => mocks.user(...a) },
}))
vi.mock('../../../lib/exportPassword', () => ({
  exportPasswordPolicy: () => ({ min_length: 8, max_length: 64 }),
  loadExportPasswordPolicy: () => Promise.resolve({ min_length: 8, max_length: 64 }),
  isExportPasswordValid: (p) => p.length >= 8,
}))

import { ExportDialog } from '../dialogs/ExportDialog'
import { Zone } from '../../../components/atelier'

const direct = { position: 'direct', missing_issuer: 'CN=Example Issuing CA,O=Example' }
const upper = { position: 'upper', missing_issuer: 'CN=Example Root,O=Example' }
const notBuilt = { position: 'not-built', missing_issuer: 'CN=Example Issuing CA,O=Example' }
const dialog = () => document.querySelector('dialog[open]')
const notice = () => dialog().querySelector('#export-chain-gap')
const show = (type, props) => render(<Zone><ExportDialog open onClose={vi.fn()} entityName="www.example.com" hasPrivateKey canExportKey
  onExport={vi.fn()} entityType={type === 'ca' ? 'ca' : 'certificate'} chainVariantsFor={{ type, id: 7 }} {...props} /></Zone>)
const status = (chain_gap, variants = []) => mocks.cert.mockResolvedValue({ data: { chain_status: { chain_gap, variants } } })

beforeEach(() => Object.values(mocks).forEach((m) => m.mockReset()))

describe('ExportDialog, incomplete chain', () => {
  it('names the CA that issued the certificate and where to import it, as a warning', async () => {
    status(direct)
    show('certificate')
    await waitFor(() => expect(notice()).toHaveTextContent('export.chainGap.direct|Example Issuing CA|shell.bar.cas'))
    expect(notice()).toHaveClass('warn')
    expect(within(notice()).getByTitle(direct.missing_issuer)).toBeInTheDocument()
  })

  it('does not raise an alarm when only a CA above is unknown', async () => {
    status(upper)
    show('certificate')
    await waitFor(() => expect(notice()).toHaveTextContent('export.chainGap.upper|Example Root|'))
    expect(notice()).not.toHaveClass('warn')
  })

  it('says that the chain could not be built, as a warning', async () => {
    status(notBuilt)
    show('certificate')
    await waitFor(() => expect(notice()).toHaveTextContent('export.chainGap.notBuilt'))
    expect(notice()).toHaveClass('warn')
  })

  it.each([
    ['a chain not built', notBuilt, false, false], ['a direct gap', direct, false, false], ['an upper gap', upper, true, false], ['no gap', null, true, true],
  ])('previews only what the file holds: %s', async (_name, gap, chain, root) => {
    status(gap)
    show('certificate')
    await waitFor(() => expect(mocks.cert).toHaveBeenCalled())
    if (gap) await waitFor(() => expect(notice()).not.toBeNull())
    fireEvent.click(within(dialog()).getByRole('checkbox', { name: /export.includeRoot/ }))
    const preview = dialog().querySelector('#export-preview').textContent
    expect([preview.includes('export.previewChain'), preview.includes('export.previewRoot')]).toEqual([chain, root])
  })

  it('says nothing when the chain is complete', async () => {
    status(null)
    show('certificate')
    await waitFor(() => expect(mocks.cert).toHaveBeenCalled())
    expect(notice()).toBeNull()
  })

  it('says nothing for a file without a chain', async () => {
    status(direct)
    show('certificate')
    await waitFor(() => expect(notice()).not.toBeNull())
    fireEvent.click(within(dialog()).getByRole('checkbox', { name: 'export.includeChain' }))
    expect(notice()).toBeNull()
    fireEvent.click(within(dialog()).getByRole('checkbox', { name: 'export.includeChain' }))
    fireEvent.click(within(dialog()).getByRole('radio', { name: /DER/ }))
    expect(notice()).toBeNull()
  })

  it('follows the chain chosen', async () => {
    status(null, [{ id: 'primary', chain_gap: null }, { id: 'cross:3', ca_name: 'X', chain_gap: upper }])
    show('certificate')
    await waitFor(() => expect(dialog().querySelector('#export-chain-variant')).not.toBeNull())
    expect(notice()).toBeNull()
    fireEvent.change(dialog().querySelector('#export-chain-variant'), { target: { value: 'cross:3' } })
    expect(notice()).toHaveTextContent('Example Root')
  })

  it('reads the default chain of a CA', async () => {
    mocks.variants.mockResolvedValue({ data: [{ id: 'cross:1', chain_gap: null }, { id: 'primary', default: true, chain_gap: upper }] })
    show('ca')
    await waitFor(() => expect(notice()).toHaveTextContent('Example Root'))
  })

  it('reads the certificate of a user', async () => {
    mocks.user.mockResolvedValue({ data: { id: 7, chain_gap: direct } })
    show('user_certificate')
    await waitFor(() => expect(notice()).toHaveTextContent('Example Issuing CA'))
  })
})
