/**
 * DeploySection — deploy targets management (#299, admin-only).
 *
 * A deploy target contains only the reusable connection: SSH/SFTP, or an
 * HTTP API with its body template (#428). Files, paths and optional reload
 * commands belong to certificate/CRL bindings.
 */
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Btn, ListView, Toolbar, SearchField, NoMatch, Pill, EmptyBlock, useClientList, useSortParam } from '../../components/atelier'
import { Modal, Notice } from '../../components/atelier/Form'
import { DeployTargetFields } from '../../components/deploy/DeployTargetFields'
import { EMPTY_TARGET_FORM, targetForm, targetPayload } from '../../components/deploy/deployForms'
import { deployService } from '../../services'
import { useNotification } from '../../contexts'
import { useClipboard } from '../../hooks/useClipboard'
import { extractData, formatDate } from '../../lib/utils'
import { useFipsMode } from '../../lib/policyAlgorithms'
import { useSectionLoad } from '../../hooks/useSectionLoad'
import { usePermission } from '../../hooks'
import DeployWizard from '../../components/deploy/DeployWizard'

// The targets by name
const BY_NAME = { key: 'name', asc: true }
const SORT_KEYS = ['name', 'kind', 'connection', 'success', 'state']

/** `onAutoRenewalChanged`: the deployment assistant turned automatic renewal on (a global setting). */
export default function DeploySection({ onAutoRenewalChanged }) {
  const { t } = useTranslation()
  const { hasPermission } = usePermission()
  const fips = useFipsMode()
  const { showSuccess, showError, showConfirm } = useNotification()

  const [targets, setTargets] = useState([])
  const [loading, setLoading] = useState(true)
  const [loadFailed, setLoadFailed] = useState(false)
  // The assistant's progress outlives its dialog, until the page is left
  const [wizardOpen, setWizardOpen] = useState(false)
  const [wizardResume, setWizardResume] = useState({})
  const [testing, setTesting] = useState(null)
  const [formOpen, setFormOpen] = useState(false)
  const [editing, setEditing] = useState(null)
  const [form, setForm] = useState(EMPTY_TARGET_FORM)
  const [saving, setSaving] = useState(false)
  const [publicKeyFor, setPublicKeyFor] = useState(null)
  const { copy, isCopied } = useClipboard(1500)
  const [search, setSearch] = useState('')
  // The search reads the name, the host and the address; the sort is in the address under this list's scope
  const needle = search.trim().toLowerCase()
  const shownTargets = needle
    ? targets.filter((target) => [target.name, target.host, target.url, target.username].some((v) => (v || '').toLowerCase().includes(needle)))
    : targets
  const sortParam = useSortParam(BY_NAME, SORT_KEYS, { scope: 'deploy' })
  const targetList = useClientList(shownTargets, {
    sortParam,
    resetKey: needle,
    sorts: {
      name: (r) => r.name, kind: (r) => r.kind || 'ssh', connection: (r) => (r.kind === 'http' ? r.url : r.host),
      success: (r) => (r.last_success_at ? Date.parse(r.last_success_at) : null), state: (r) => (r.enabled ? 0 : 1),
    },
  })

  const load = async () => {
    try {
      setTargets(extractData(await deployService.getTargets()) || [])
      setLoadFailed(false)
    } catch (err) {
      setLoadFailed(true)
      showError(err?.message || t('deploy.loadFailed'))
    } finally {
      setLoading(false)
    }
  }
  const track = useSectionLoad()
  useEffect(() => { track(load()) }, [track]) // eslint-disable-line react-hooks/exhaustive-deps

  const openCreate = () => {
    setEditing(null)
    setForm(EMPTY_TARGET_FORM)
    setFormOpen(true)
  }

  const openEdit = (target) => {
    setEditing(target)
    setForm(targetForm(target))
    setFormOpen(true)
  }

  const isHttp = form.kind === 'http'

  const handleSubmit = async (e) => {
    e?.preventDefault?.()
    setSaving(true)
    try {
      const payload = targetPayload(form, { editing: Boolean(editing) })
      if (editing) {
        await deployService.updateTarget(editing.id, payload)
        showSuccess(t('deploy.targetUpdated'))
      } else {
        const created = extractData(await deployService.createTarget(payload))
        showSuccess(t('deploy.targetCreated'))
        if (created?.public_key && !form.private_key.trim()) setPublicKeyFor(created)
      }
      setFormOpen(false)
      await load()
    } catch (err) {
      showError(err?.message || t('deploy.saveFailed'))
    } finally {
      setSaving(false)
    }
  }

  const handleTest = async (target) => {
    setTesting(target.id)
    try {
      const result = extractData(await deployService.testTarget(target.id))
      showSuccess(target.kind === 'http'
        ? t('deploy.testOkHttp', { status: result?.status_code ?? '?' })
        : t('deploy.testOk', { fingerprint: result?.host_key_fingerprint || '?' }))
      await load()
    } catch (err) {
      showError(err?.message || t('deploy.testFailed'))
    } finally {
      setTesting(null)
    }
  }

  const handleResetHostKey = async () => {
    if (!editing) return
    const confirmed = await showConfirm(t('deploy.resetHostKeyConfirm', { name: editing.name }), {
      title: t('deploy.resetHostKey'), variant: 'danger', confirmText: t('deploy.resetHostKey'),
    })
    if (!confirmed) return
    try {
      await deployService.updateTarget(editing.id, { reset_host_key: true })
      showSuccess(t('deploy.hostKeyReset'))
      setFormOpen(false)
      await load()
    } catch (err) {
      showError(err?.message || t('deploy.saveFailed'))
    }
  }

  const handleDelete = async (target) => {
    const confirmed = await showConfirm(t('deploy.deleteConfirm', { name: target.name }), {
      title: t('deploy.deleteTarget'), variant: 'danger', confirmText: t('common.delete'),
    })
    if (!confirmed) return
    try {
      await deployService.deleteTarget(target.id)
      showSuccess(t('deploy.targetDeleted'))
      await load()
    } catch (err) {
      showError(err?.message || t('deploy.deleteFailed'))
    }
  }

  const copyPublicKey = () => copy(publicKeyFor?.public_key || '')

  const closeForm = () => { if (!saving) setFormOpen(false) }
  // The module list of the Active Directory section: the name opens the form, the row holds the actions
  const connection = (target) => (target.kind === 'http' ? `${target.http_method} ${target.url}` : `${target.username}@${target.host}:${target.port}`)
  const delivery = (target) => (target.kind === 'http'
    ? (target.allow_private_key ? t('deploy.httpSendsKey') : t('deploy.httpCertOnly'))
    : target.host_key_pinned
      ? t('deploy.hostKeyPinned', { fingerprint: target.host_key_fingerprint })
      : t('deploy.hostKeyNotPinned'))
  const rowActions = (target) => [
    ...(target.kind !== 'http' ? [{ icon: 'key', label: t('deploy.showPublicKey'), onClick: () => setPublicKeyFor(target) }] : []),
    { icon: 'send', label: t('deploy.testConnection'), disabled: testing === target.id, onClick: () => handleTest(target) },
    { icon: 'edit', label: t('common.edit'), onClick: () => openEdit(target) },
    { icon: 'trash', label: t('common.delete'), danger: true, write: true, onClick: () => handleDelete(target) },
  ]
  const canDeploy = hasPermission('write:deploy')
  const wizardAction = { label: t('deploy.wizard.openSettings'), icon: 'upload', onClick: () => setWizardOpen(true), primary: true, write: false, disabled: loadFailed }
  const empty = (
    <EmptyBlock id="deploy" icon="upload" title={t('deploy.noTargets')} text={t('deploy.noTargetsDescription')}
      action={[...(canDeploy ? [wizardAction] : []), { label: t('deploy.addTarget'), icon: 'plus', onClick: openCreate, primary: !canDeploy, write: true }]} />
  )
  // Without any target the section keeps its empty block alone, the table comes with the first one
  const list = !loading && targets.length === 0 ? empty : (
    <>
      <ListView label={t('deploy.targets')} icon="upload" list={targetList} nameSort="name" loading={loading} scrollId="deploy-scroll" cardActions
        title={(target) => target.name}
        status={(target) => (
          <span className="row-actions">
            <Pill tone={target.enabled ? 'good' : 'muted'} label={target.enabled ? t('common.enabled') : t('common.disabled')} />
            {target.failure_count > 0 && <Pill tone="bad" label={t('deploy.failures', { count: target.failure_count })} />}
          </span>
        )}
        onOpen={openEdit}
        toolbar={(
          <Toolbar>
            <SearchField id="deploy-search" label={t('common.search')} placeholder={t('deploy.searchPlaceholder')} value={search} onChange={setSearch} />
          </Toolbar>
        )}
        columns={[
          { id: 'kind', label: t('deploy.kindColumn'), cell: (target) => <Pill icon={target.kind === 'http' ? 'globe' : 'terminal'} label={t(`deploy.kind_${target.kind === 'http' ? 'http' : 'ssh'}`)} />,
            kind: 'fit', priority: 3, sort: 'kind' },
          { id: 'connection', label: t('deploy.connectionColumn'), cell: (target) => <span className="mono">{connection(target)}</span>, title: connection,
            kind: 'text', priority: 2, grow: true, sort: 'connection' },
          { id: 'delivery', label: t('deploy.deliveryColumn'), cell: delivery, title: delivery, kind: 'text', priority: 4 },
          { id: 'success', label: t('deploy.lastSuccessColumn'), cell: (target) => (target.last_success_at ? formatDate(target.last_success_at) : '—'),
            kind: 'fit', priority: 3, labelled: true, sort: 'success' },
          { status: true, sort: 'state' },
        ]}
        rowActions={rowActions}
        empty={<NoMatch title={t('common.noResults')} resetLabel={t('common.clear')} onReset={() => setSearch('')} />}
        footer={targetList.paged ? { range: t('table.range', { start: targetList.start, end: targetList.end, total: targetList.total }) } : undefined} />
      {targets.length > 0 && (
        <div className="settings-actions">
          {canDeploy && (
            <Btn icon="upload" data-action="deploy-wizard" disabled={loading || loadFailed || undefined} onClick={() => setWizardOpen(true)}>{t('deploy.wizard.openSettings')}</Btn>
          )}
          <Btn tone="primary" icon="plus" onClick={openCreate}>{t('deploy.addTarget')}</Btn>
        </div>
      )}
    </>
  )

  return (
    <>
      <Notice><strong>{t('deploy.helpTitle')}</strong>{' '}{t('deploy.helpDescription')}</Notice>
      {list}

      {/* Create / edit: the mockup's dialog form */}
      <Modal open={formOpen} onClose={closeForm} title={editing ? t('deploy.editTarget') : t('deploy.addTarget')}>
        <form onSubmit={handleSubmit}>
          <div className="form-fields">
            <DeployTargetFields form={form} setForm={setForm} editing={editing} fips={fips} />
          </div>
          <div className="modal-actions">
            {!isHttp && editing?.host_key_pinned && (
              <Btn tone="danger" onClick={handleResetHostKey} disabled={saving || undefined}>{t('deploy.resetHostKey')}</Btn>
            )}
            <button type="button" className="btn" data-action="close-modal" disabled={saving || undefined} onClick={() => setFormOpen(false)}>{t('common.cancel')}</button>
            <Btn type="submit" tone="primary" icon="check" disabled={saving || undefined}>{editing ? t('common.save') : t('common.create')}</Btn>
          </div>
        </form>
      </Modal>

      {wizardOpen && (
        <DeployWizard resume={wizardResume} onResume={(patch) => setWizardResume((r) => ({ ...r, ...patch }))}
          onClose={() => { setWizardOpen(false); load() }}
          onFinish={() => { setWizardResume({}); setWizardOpen(false); load() }}
          onAutoRenewalChanged={onAutoRenewalChanged} />
      )}

      {/* Public key: install it in the target's authorized_keys */}
      <Modal open={!!publicKeyFor} onClose={() => setPublicKeyFor(null)} title={t('deploy.publicKeyTitle')}>
        <div className="settings-stack">
          <p className="small muted">{t('deploy.publicKeyHint', { username: publicKeyFor?.username || '' })}</p>
          <pre className="public-key mono">{publicKeyFor?.public_key || t('deploy.publicKeyUnavailable')}</pre>
        </div>
        <div className="modal-actions">
          <Btn icon={isCopied() ? 'check' : 'copy'} onClick={copyPublicKey} disabled={!publicKeyFor?.public_key || undefined}>{t('common.copy')}</Btn>
          <button type="button" className="btn primary" data-write="false" data-action="close-modal" onClick={() => setPublicKeyFor(null)}>{t('common.close')}</button>
        </div>
      </Modal>
    </>
  )
}
