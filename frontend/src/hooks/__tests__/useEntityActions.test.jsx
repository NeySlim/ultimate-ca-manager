/**
 * useEntityActions: which actions an entity offers, to whom, and what the
 * guarded ones do when a surface calls them anyway.
 */
import { renderHook, act, render, screen, fireEvent, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const notify = vi.hoisted(() => ({
  showSuccess: vi.fn(), showError: vi.fn(), showWarning: vi.fn(),
  showConfirm: vi.fn(), showPrompt: vi.fn(),
}))
const svc = vi.hoisted(() => ({
  certs: { delete: vi.fn(), revoke: vi.fn(), unhold: vi.fn(), liftLocalRevocation: vi.fn(), export: vi.fn(), renew: vi.fn(), rename: vi.fn(), getById: vi.fn() },
  cas: { delete: vi.fn(), revoke: vi.fn(), export: vi.fn(), getById: vi.fn(), renewCsr: vi.fn(), downloadCsr: vi.fn() },
}))

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key) => key }),
  Trans: ({ children }) => children,
  initReactI18next: { type: '3rdParty', init: () => {} },
}))
vi.mock('../../contexts', () => ({
  useNotification: () => notify,
  useMobile: () => ({ isMobile: false, isTablet: false }),
}))
vi.mock('../../contexts/AuthContext', () => ({ useAuth: () => ({ permissions: [] }) }))
vi.mock('../../services', () => ({
  certificatesService: svc.certs,
  casService: svc.cas,
  userCertificatesService: { delete: vi.fn(), revoke: vi.fn(), export: vi.fn() },
  truststoreService: { delete: vi.fn(), export: vi.fn() },
}))

import { useEntityActions } from '../useEntityActions'

const rights = (granted = [], scopes = []) => ({
  canWrite: (r) => granted.includes(`write:${r}`),
  canDelete: (r) => granted.includes(`delete:${r}`),
  hasPermission: (s) => scopes.includes(s),
})

const CERT = {
  id: 4, common_name: 'web.example.com', status: 'valid', revoked: false,
  has_private_key: true, valid_to: '2030-01-01T00:00:00Z',
}
const CA = {
  id: 9, common_name: 'Sub CA', type: 'intermediate', is_root: false, parent_id: 1,
  has_private_key: true, revoked: false, pending: false, offline: false,
}

const run = (type, entity, permissions, extra = {}) =>
  renderHook(() => useEntityActions({ type, entity, permissions, onClose: vi.fn(), ...extra })).result.current

const visible = (r) => r.actions.filter(a => a.visible && a.inBar !== false).map(a => a.id)

beforeEach(() => vi.clearAllMocks())

describe('certificate actions by permission', () => {
  it('hides revocation from a principal without write:certificates', () => {
    expect(visible(run('certificate', CERT, rights()))).not.toContain('revoke')
    expect(visible(run('certificate', CERT, rights(['write:certificates'])))).toContain('revoke')
  })

  it('offers Remove Hold only to a certificate that is on hold', () => {
    const w = rights(['write:certificates'])
    expect(visible(run('certificate', CERT, w))).not.toContain('unhold')
    const held = { ...CERT, revoked: true, revoke_reason: 'certificateHold', status: 'revoked' }
    expect(visible(run('certificate', held, w))).toContain('unhold')
    const revoked = { ...CERT, revoked: true, revoke_reason: 'keyCompromise', status: 'revoked' }
    expect(visible(run('certificate', revoked, w))).not.toContain('unhold')
  })

  it('offers recovery of an archived key only with write:key_recovery', () => {
    expect(visible(run('certificate', CERT, rights()))).not.toContain('keyRecovery')
    expect(visible(run('certificate', CERT, rights([], ['write:key_recovery'])))).toContain('keyRecovery')
  })

  it('offers delete on the resource of the type, not on certificates', () => {
    expect(visible(run('truststore', { id: 1, name: 'root' }, rights(['delete:certificates'])))).not.toContain('delete')
    expect(visible(run('truststore', { id: 1, name: 'root' }, rights(['delete:truststore'])))).toContain('delete')
  })
})

// The certificate list keeps one action per row (export): the rest lives here
describe('what a list row leaves to the detail', () => {
  const ALL = rights(['write:certificates', 'delete:certificates'])
  const OFFERED = ['export', 'rename', 'renew', 'revoke', 'delete']
  const offered = (entity, permissions) => visible(run('certificate', entity, permissions)).filter((id) => OFFERED.includes(id))

  it('offers export, rename, renew, revoke and delete to a writer who may delete', () => {
    expect(offered(CERT, ALL)).toEqual(OFFERED)
  })

  it('offers a read-only principal the export alone', () => {
    expect(offered(CERT, rights())).toEqual(['export'])
  })

  it('gates delete on delete:certificates alone', () => {
    expect(offered(CERT, rights(['write:certificates']))).toEqual(['export', 'rename', 'renew', 'revoke'])
    expect(offered(CERT, rights(['delete:certificates']))).toEqual(['export', 'delete'])
  })

  it('offers the key upload only to a writer, on a certificate that holds no key', () => {
    expect(visible(run('certificate', { ...CERT, has_private_key: false }, ALL))).toContain('uploadKey')
    expect(visible(run('certificate', CERT, ALL))).not.toContain('uploadKey')
    expect(visible(run('certificate', { ...CERT, has_private_key: false }, rights()))).not.toContain('uploadKey')
    expect(visible(run('ca', { ...CA, has_private_key: false }, rights(['write:cas'])))).not.toContain('uploadKey')
  })

  it('offers neither renew nor revoke on a revoked certificate, nor renew without its key', () => {
    expect(offered({ ...CERT, revoked: true, status: 'revoked' }, ALL)).toEqual(['export', 'rename', 'delete'])
    expect(offered({ ...CERT, has_private_key: false }, ALL)).toEqual(['export', 'rename', 'revoke', 'delete'])
  })

  it('renames through the service, with the description on hand as the default', async () => {
    notify.showPrompt.mockResolvedValueOnce('  Back door  ')
    svc.certs.rename.mockResolvedValue({ data: { ...CERT, descr: 'Back door' } })
    const r = run('certificate', { ...CERT, descr: 'Front door' }, ALL)
    await act(async () => { await r.actions.find(a => a.id === 'rename').onClick() })
    expect(svc.certs.rename).toHaveBeenCalledWith(4, 'Back door')
    expect(notify.showPrompt.mock.calls[0][1].defaultValue).toBe('Front door')
    expect(notify.showSuccess).toHaveBeenCalledWith('certificates.renameSuccess')
  })

  it('renews a Microsoft CA certificate through the shared confirmation', async () => {
    notify.showConfirm.mockResolvedValueOnce(true)
    svc.certs.renew.mockResolvedValue({ data: { id: 4 } })
    const r = run('certificate', { ...CERT, source: 'msca' }, ALL)
    await act(async () => { await r.actions.find(a => a.id === 'renew').onClick() })
    expect(svc.certs.renew).toHaveBeenCalledWith(4, {})
    expect(notify.showConfirm.mock.calls[0][1].title).toBe('certificates.issueForm.titleRenew')
  })

  it('renews a certificate UCM signed through the renewal form, on one screen', async () => {
    svc.certs.renew.mockResolvedValue({ data: { id: 4 } })
    function Harness() {
      const r = useEntityActions({ type: 'certificate', entity: CERT, permissions: ALL, onClose: vi.fn() })
      return <>{r.actions.map(a => <button key={a.id} type="button" onClick={a.onClick}>{`action-${a.id}`}</button>)}{r.modals}</>
    }
    render(<Harness />)
    fireEvent.click(screen.getByText('action-renew'))
    expect(await screen.findByRole('heading', { name: 'certificates.issueForm.titleRenew' })).toBeTruthy()
    expect(notify.showPrompt).not.toHaveBeenCalled()
    fireEvent.click(await screen.findByTestId('issue-submit'))
    await waitFor(() => expect(svc.certs.renew).toHaveBeenCalledWith(4, {}))
  })

  it('keeps its surface open under and after the result screen of a renewal, and reloads its certificate', async () => {
    svc.certs.renew.mockResolvedValue({ data: { id: 4, common_name: 'web.example.com' } })
    svc.certs.getById.mockResolvedValue({ data: { ...CERT, valid_to: '2031-01-01T00:00:00Z' } })
    const onClose = vi.fn()
    const onChanged = vi.fn()
    const onOpenEntity = vi.fn()
    function Harness() {
      const r = useEntityActions({ type: 'certificate', entity: CERT, permissions: ALL, onClose, onChanged, onOpenEntity })
      return <>{r.actions.map(a => <button key={a.id} type="button" onClick={a.onClick}>{`action-${a.id}`}</button>)}{r.modals}</>
    }
    const renewOnce = async () => {
      fireEvent.click(screen.getByText('action-renew'))
      fireEvent.click(await screen.findByTestId('issue-submit'))
      return screen.findByTestId('issue-result')
    }
    render(<Harness />)
    const result = await renewOnce()
    fireEvent.click(within(result).getByRole('button', { name: 'common.close' }))
    // The inspector stays on the certificate, renewed in place, and shows it as the server now has it
    await waitFor(() => expect(onChanged).toHaveBeenCalledWith(expect.objectContaining({ id: 4, valid_to: '2031-01-01T00:00:00Z' })))
    expect(svc.certs.getById).toHaveBeenCalledWith(4)
    expect(onClose).not.toHaveBeenCalled()
    expect(onOpenEntity).not.toHaveBeenCalled()
    // "View the certificate" reloads it the same way and opens the renewed certificate
    const again = await renewOnce()
    fireEvent.click(within(again).getByRole('button', { name: /resultViewCertificate/ }))
    await waitFor(() => expect(onOpenEntity).toHaveBeenCalledWith('certificate', 4))
    await waitFor(() => expect(onChanged).toHaveBeenCalledTimes(2))
    expect(onClose).not.toHaveBeenCalled()
  })

  it('sends a still-valid certificate to the revocation dialog before deleting it', async () => {
    notify.showConfirm.mockResolvedValueOnce(false)
    const r = run('certificate', CERT, ALL)
    await act(async () => { await r.actions.find(a => a.id === 'delete').onClick() })
    expect(notify.showConfirm.mock.calls[0][0]).toBe('certificates.deleteNeedsRevoke')
    expect(svc.certs.delete).not.toHaveBeenCalled()
  })
})

// Issue #450: a CA held without its key publishes no revocation
describe('certificates of a CA whose revocations UCM does not publish', () => {
  const ALL = rights(['write:certificates', 'delete:certificates'])
  const ADMIN = rights(['write:certificates', 'delete:certificates'], ['admin:system'])
  const REVOKED = { ...CERT, revoked: true, status: 'revoked', revoke_reason: 'superseded', revocation_published: false }

  it('deletes a still-valid certificate without sending it to the revocation dialog', async () => {
    notify.showConfirm.mockResolvedValueOnce(true)
    svc.certs.delete.mockResolvedValue({})
    const r = run('certificate', { ...CERT, revocation_published: false }, ALL)
    await act(async () => { await r.actions.find(a => a.id === 'delete').onClick() })
    expect(notify.showConfirm.mock.calls[0][0]).toBe('certificates.deleteUnrevocable')
    expect(svc.certs.delete).toHaveBeenCalledWith(4)
    expect(svc.certs.revoke).not.toHaveBeenCalled()
  })

  it('says it too of a short-lived certificate, naming it (#477)', async () => {
    notify.showConfirm.mockResolvedValueOnce(false)
    const r = run('certificate', { ...CERT, revocation_published: false, no_rev_avail: true }, ALL)
    await act(async () => { await r.actions.find(a => a.id === 'delete').onClick() })
    expect(notify.showConfirm.mock.calls[0][0]).toBe('certificates.deleteUnrevocable')
    expect(svc.certs.delete).not.toHaveBeenCalled()
  })

  it('offers the lift to an administrator only, and only when the server allows it', () => {
    expect(visible(run('certificate', { ...REVOKED, local_revocation_lift: 'local' }, ADMIN))).toContain('liftLocalRevocation')
    expect(visible(run('certificate', { ...REVOKED, local_revocation_lift: 'local' }, ALL))).not.toContain('liftLocalRevocation')
    expect(visible(run('certificate', { ...REVOKED, local_revocation_lift: null }, ADMIN))).not.toContain('liftLocalRevocation')
  })

  it('lifts a local revocation once confirmed, and nothing when the dialog is dismissed', async () => {
    notify.showConfirm.mockResolvedValueOnce(false)
    let r = run('certificate', { ...REVOKED, local_revocation_lift: 'local' }, ADMIN)
    await act(async () => { await r.actions.find(a => a.id === 'liftLocalRevocation').onClick() })
    expect(svc.certs.liftLocalRevocation).not.toHaveBeenCalled()
    notify.showConfirm.mockResolvedValueOnce(true)
    svc.certs.liftLocalRevocation.mockResolvedValue({ data: { ...CERT } })
    r = run('certificate', { ...REVOKED, local_revocation_lift: 'local' }, ADMIN)
    await act(async () => { await r.actions.find(a => a.id === 'liftLocalRevocation').onClick() })
    expect(notify.showConfirm.mock.calls[1][0]).toBe('certificates.liftLocalRevocationWarning')
    expect(svc.certs.liftLocalRevocation).toHaveBeenCalledWith(4, { acknowledgeUnknown: false })
    expect(notify.showSuccess).toHaveBeenCalledWith('certificates.localRevocationLifted')
  })

  it('says the risk of a revocation of unknown publication, and acknowledges it once confirmed', async () => {
    notify.showConfirm.mockResolvedValueOnce(true)
    svc.certs.liftLocalRevocation.mockResolvedValue({ data: { ...CERT } })
    const r = run('certificate', { ...REVOKED, local_revocation_lift: 'unknown' }, ADMIN)
    await act(async () => { await r.actions.find(a => a.id === 'liftLocalRevocation').onClick() })
    expect(notify.showConfirm.mock.calls[0][0]).toBe('certificates.liftLocalRevocationUnknownRisk')
    expect(svc.certs.liftLocalRevocation).toHaveBeenCalledWith(4, { acknowledgeUnknown: true })
  })

  it('says that a key revoked as compromised stays refused after the lift', async () => {
    notify.showConfirm.mockResolvedValueOnce(false)
    const r = run('certificate', { ...REVOKED, revoke_reason: 'keyCompromise', local_revocation_lift: 'local' }, ADMIN)
    await act(async () => { await r.actions.find(a => a.id === 'liftLocalRevocation').onClick() })
    expect(notify.showConfirm.mock.calls[0][0]).toBe(
      'certificates.liftLocalRevocationWarning certificates.liftLocalRevocationKeyStaysRefused')
  })
})

describe('key export', () => {
  const open = (permissions) => {
    function Probe() {
      const { actions, modals } = useEntityActions({ type: 'certificate', entity: CERT, permissions, onClose: vi.fn() })
      return <>{actions.find(a => a.id === 'export').label}<button onClick={actions.find(a => a.id === 'export').onClick}>go</button>{modals}</>
    }
    render(<Probe />)
    fireEvent.click(screen.getByText('go'))
  }

  const radio = (label) => screen.getByText(label).closest('label').querySelector('input[type="radio"]')

  it('refuses key formats without read:private_keys', () => {
    open(rights(['write:certificates']))
    expect(radio('PKCS#12')).toBeDisabled()
    expect(radio('PEM')).toBeEnabled()
  })

  it('offers them with read:private_keys', () => {
    open(rights(['write:certificates'], ['read:private_keys']))
    expect(radio('PKCS#12')).toBeEnabled()
  })
})

describe('CA actions', () => {
  it('shows key import only for a CA that holds no key, and offline only for one that does', () => {
    const w = rights(['write:cas'])
    const withKey = run('ca', CA, w)
    expect(withKey.handler('importKey')).toBeNull()
    expect(withKey.handler('offline')).toBeTypeOf('function')
    const noKey = run('ca', { ...CA, has_private_key: false, certificate_only: true }, w)
    expect(noKey.handler('importKey')).toBeTypeOf('function')
    expect(noKey.handler('offline')).toBeNull()
  })

  it('offers an HSM key to a keyless CA only with write:cas and read:hsm, outside the action bar', () => {
    const keyless = { ...CA, has_private_key: false, certificate_only: true }
    expect(run('ca', keyless, rights(['write:cas'])).handler('attachHsmKey')).toBeNull()
    expect(run('ca', keyless, rights([], ['read:hsm'])).handler('attachHsmKey')).toBeNull()
    expect(run('ca', CA, rights(['write:cas'], ['read:hsm'])).handler('attachHsmKey')).toBeNull()
    const allowed = run('ca', keyless, rights(['write:cas'], ['read:hsm']))
    expect(allowed.handler('attachHsmKey')).toBeTypeOf('function')
    expect(visible(allowed)).not.toContain('attachHsmKey')
  })

  it('keeps key import out of the action bar', () => {
    expect(visible(run('ca', { ...CA, has_private_key: false, certificate_only: true }, rights(['write:cas'])))).not.toContain('importKey')
  })

  it('revokes a root CA through no one: it has no parent to sign the revocation', () => {
    const root = { ...CA, type: 'root', is_root: true, parent_id: null }
    expect(visible(run('ca', root, rights(['write:cas'])))).not.toContain('revoke')
  })

  it('offers pins only with both write:cas and write:templates', () => {
    expect(visible(run('ca', CA, rights(['write:cas'])))).not.toContain('pins')
    expect(visible(run('ca', CA, rights(['write:cas', 'write:templates'])))).toContain('pins')
  })
})

describe('delete guard', () => {
  it('sends nothing when a surface calls delete without delete rights', async () => {
    const r = run('certificate', { ...CERT, status: 'revoked', revoked: true }, rights(['write:certificates']))
    const del = r.actions.find(a => a.id === 'delete')
    expect(del.visible).toBe(false)
    await act(async () => { await del.onClick() })
    expect(notify.showConfirm).not.toHaveBeenCalled()
    expect(svc.certs.delete).not.toHaveBeenCalled()
  })

  it('deletes a revoked certificate after confirmation and closes the surface', async () => {
    notify.showConfirm.mockResolvedValueOnce(true)
    svc.certs.delete.mockResolvedValue({})
    const onClose = vi.fn()
    const r = run('certificate', { ...CERT, status: 'revoked', revoked: true }, rights(['delete:certificates']), { onClose })
    await act(async () => { await r.actions.find(a => a.id === 'delete').onClick() })
    expect(svc.certs.delete).toHaveBeenCalledWith(4)
    expect(onClose).toHaveBeenCalled()
  })
})

describe('what a surface does after an action', () => {
  const caRevoked = { id: 9, revoked: true, common_name: 'Sub CA' }
  const confirmRevoke = async (type, entity, extra) => {
    const onChanged = vi.fn(); const onClose = vi.fn()
    let api
    function Probe() {
      api = useEntityActions({ type, entity, permissions: rights(['write:cas', 'write:certificates']), onChanged, onClose, ...extra })
      return null
    }
    render(<Probe />)
    // the confirm handler is what the revoke modal calls
    const modalEl = api.modals.props.children.find(c => c?.props?.onConfirm)
    await act(async () => { await modalEl.props.onConfirm('keyCompromise', {}) })
    return { onChanged, onClose }
  }

  it('keeps a slide-over open after revoking a CA and hands it the revoked CA', async () => {
    svc.cas.revoke.mockResolvedValue({ data: caRevoked })
    svc.cas.getById.mockResolvedValue({ data: caRevoked })
    const { onChanged, onClose } = await confirmRevoke('ca', CA, { afterMutation: 'refresh' })
    expect(onClose).not.toHaveBeenCalled()
    expect(onChanged).toHaveBeenCalledWith(expect.objectContaining({ id: 9, revoked: true }))
  })

  it('warns with the server message when the issuing CA was not told of the revocation', async () => {
    const message = 'Certificate revoked in UCM only: the ACME CA was not notified'
    svc.certs.revoke.mockResolvedValue({ data: { ...CERT, revoked: true }, message, meta: { acme_local_only: true } })
    svc.certs.getById.mockResolvedValue({ data: { ...CERT, revoked: true } })
    await confirmRevoke('certificate', CERT)
    expect(notify.showWarning).toHaveBeenCalledWith(message)
    expect(notify.showSuccess).not.toHaveBeenCalledWith('messages.success.other.revoked')
  })

  it.each([['certificate', CERT, 'certs'], ['ca', CA, 'cas']])('warns, and never says success alone, when the revocation of a %s is not published', async (type, entity, service) => {
    const answer = { ...entity, revoked: true, revocation_publication: { status: 'pending', cause: 'ca_offline' }, warning_codes: ['parent_crl_not_regenerated'] }
    svc[service].revoke.mockResolvedValue({ data: answer, message: 'Certificate revoked successfully' })
    svc[service].getById.mockResolvedValue({ data: answer })
    await confirmRevoke(type, entity)
    expect(notify.showSuccess).not.toHaveBeenCalled()
    expect(notify.showWarning).toHaveBeenCalledTimes(1)
    expect(notify.showWarning.mock.calls[0][0]).toContain('revocation.publication.todo.ca_offline')
  })

  it('closes the detail window after revoking a CA, as it always did', async () => {
    svc.cas.revoke.mockResolvedValue({ data: caRevoked })
    const { onClose } = await confirmRevoke('ca', CA)
    expect(onClose).toHaveBeenCalled()
  })

  it('closes the detail window after removing a hold and keeps a slide-over open', async () => {
    notify.showConfirm.mockResolvedValue(true)
    svc.certs.unhold.mockResolvedValue({})
    svc.certs.getById.mockResolvedValue({ data: { ...CERT, revoked: false } })
    const held = { ...CERT, revoked: true, revoke_reason: 'certificateHold', status: 'revoked' }
    const w = rights(['write:certificates'])
    const onClose = vi.fn(); const onChanged = vi.fn()
    const win = run('certificate', held, w, { onClose })
    await act(async () => { await win.handler('unhold')() })
    expect(onClose).toHaveBeenCalled()
    const onClose2 = vi.fn()
    const so = run('certificate', held, w, { onClose: onClose2, onChanged, afterMutation: 'refresh' })
    await act(async () => { await so.handler('unhold')() })
    expect(onClose2).not.toHaveBeenCalled()
    expect(onChanged).toHaveBeenCalled()
  })

  it('names the linked certificate when removing a hold lifts it too', async () => {
    notify.showConfirm.mockResolvedValue(true)
    svc.certs.unhold.mockResolvedValue({ data: { related_unheld: 8 } })
    svc.certs.getById.mockResolvedValue({ data: { ...CERT, revoked: false } })
    const held = { ...CERT, revoked: true, revoke_reason: 'certificateHold', status: 'revoked', related_certificate_id: 8, related_on_hold_id: 8 }
    const r = run('certificate', held, rights(['write:certificates']), { onClose: vi.fn() })
    await act(async () => { await r.handler('unhold')() })
    expect(notify.showConfirm.mock.calls.at(-1)[0]).toBe('certificates.unholdWarningRelated')
    expect(notify.showSuccess).toHaveBeenLastCalledWith('certificates.unheldWithRelated')
  })

  it('does not announce the linked certificate when the unhold will leave it alone', async () => {
    notify.showConfirm.mockResolvedValue(true)
    svc.certs.unhold.mockResolvedValue({ data: {} })
    svc.certs.getById.mockResolvedValue({ data: { ...CERT, revoked: false } })
    // Linked, but archived, not mutual or not on hold: the server reports no partner to lift
    const held = { ...CERT, revoked: true, revoke_reason: 'certificateHold', status: 'revoked', related_certificate_id: 8, related_on_hold_id: null }
    const r = run('certificate', held, rights(['write:certificates']), { onClose: vi.fn() })
    await act(async () => { await r.handler('unhold')() })
    expect(notify.showConfirm.mock.calls.at(-1)[0]).toBe('certificates.unholdWarning')
  })

  it('keeps the single-certificate wording without a linked certificate', async () => {
    notify.showConfirm.mockResolvedValue(true)
    svc.certs.unhold.mockResolvedValue({ data: {} })
    svc.certs.getById.mockResolvedValue({ data: { ...CERT, revoked: false } })
    const held = { ...CERT, revoked: true, revoke_reason: 'certificateHold', status: 'revoked' }
    const r = run('certificate', held, rights(['write:certificates']), { onClose: vi.fn() })
    await act(async () => { await r.handler('unhold')() })
    expect(notify.showConfirm.mock.calls.at(-1)[0]).toBe('certificates.unholdWarning')
    expect(notify.showSuccess).toHaveBeenLastCalledWith('certificates.unheld')
  })

  it('closes after a delete even on a slide-over: the entity is gone', async () => {
    notify.showConfirm.mockResolvedValueOnce(true)
    svc.certs.delete.mockResolvedValue({})
    const onClose = vi.fn()
    const r = run('certificate', { ...CERT, status: 'revoked', revoked: true }, rights(['delete:certificates']), { onClose, afterMutation: 'refresh' })
    await act(async () => { await r.actions.find(a => a.id === 'delete').onClick() })
    expect(onClose).toHaveBeenCalled()
  })
})

describe('permissions override', () => {
  it('keeps the ambient function when a caller passes undefined for it', () => {
    const r = () => renderHook(() => useEntityActions({
      type: 'certificate', entity: CERT, permissions: { canWrite: undefined, canDelete: undefined, hasPermission: undefined }, onClose: vi.fn(),
    })).result.current
    expect(r().actions.length).toBeGreaterThan(0)
  })
})
