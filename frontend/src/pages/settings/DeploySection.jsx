/**
 * DeploySection — deploy targets management (#299, admin-only).
 *
 * A deploy target contains only the reusable connection: SSH/SFTP, or an
 * HTTP API with its body template (#428). Files, paths and optional reload
 * commands belong to certificate/CRL bindings.
 */
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Btn, EmptyBlock, HeadActions, LoadCause, LoadError, Pill } from '../../components/atelier'
import { Modal } from '../../components/atelier/Form'
import ObjectList from '../../components/settings/ObjectList'
import { DeployTargetFields } from '../../components/deploy/DeployTargetFields'
import { EMPTY_TARGET_FORM, targetForm, targetPayload } from '../../components/deploy/deployForms'
import { deployService } from '../../services'
import { useNotification } from '../../contexts'
import { useClipboard } from '../../hooks/useClipboard'
import { extractData, formatDate } from '../../lib/utils'
import { useFipsMode } from '../../lib/policyAlgorithms'
import { usePermission } from '../../hooks'
import DeployWizard from '../../components/deploy/DeployWizard'

export default function DeploySection() {
  const { t } = useTranslation()
  const { hasPermission } = usePermission()
  const fips = useFipsMode()
  const { showSuccess, showError, showConfirm } = useNotification()

  const [targets, setTargets] = useState([])
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState(null)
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

  const load = async () => {
    try {
      setTargets(extractData(await deployService.getTargets()) || [])
      setLoadError(null)
    } catch (err) {
      setLoadError(err)
      if (targets.length) showError(err?.message || t('deploy.loadFailed'))
    } finally {
      setLoading(false)
    }
  }
  useEffect(() => { load() }, []) // eslint-disable-line react-hooks/exhaustive-deps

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
  const connection = (target) => (target.kind === 'http' ? `${target.http_method} ${target.url}` : `${target.username}@${target.host}:${target.port}`)
  const delivery = (target) => (target.kind === 'http'
    ? (target.allow_private_key ? t('deploy.httpSendsKey') : t('deploy.httpCertOnly'))
    : target.host_key_pinned
      ? t('deploy.hostKeyPinned', { fingerprint: target.host_key_fingerprint })
      : t('deploy.hostKeyNotPinned'))
  const canDeploy = hasPermission('write:deploy')
  const actions = (target) => ({
    main: { id: 'test', icon: 'send', label: t('deploy.testConnection'), disabled: testing === target.id, onClick: () => handleTest(target) },
    more: [
      { id: 'edit', icon: 'edit', label: t('common.edit'), onClick: () => openEdit(target) },
      target.kind !== 'http' && { id: 'key', icon: 'key', label: t('deploy.showPublicKey'), onClick: () => setPublicKeyFor(target) },
      { id: 'delete', icon: 'trash', label: t('common.delete'), write: true, danger: true, onClick: () => handleDelete(target) },
    ],
  })
  if (loadError && !targets.length) return <LoadError id="deploy" title={t('deploy.loadFailed')} cause={<LoadCause error={loadError} />} onRetry={load} />
  return (
    <>
      {(loading || targets.length > 0) && (
        <HeadActions title={t('settings.tabs.deploy')} more={[{ id: 'add-target', icon: 'plus', label: t('deploy.addTarget'), write: true, onClick: openCreate, button: {} }]}
          actions={canDeploy && <Btn tone="primary" write={false} icon="upload" data-action="deploy-wizard" disabled={loading || undefined} onClick={() => setWizardOpen(true)}>{t('deploy.wizard.openSettings')}</Btn>} />
      )}
      <ObjectList scope="deploy" icon="upload" label={t('deploy.targets')} rows={targets} loading={loading}
        words={(target) => [target.name, target.host, target.url, target.username]} searchLabel={t('deploy.searchPlaceholder')}
        columns={[
          { id: 'kind', label: t('deploy.kindColumn'), cell: (target) => <Pill icon={target.kind === 'http' ? 'globe' : 'terminal'} label={t(`deploy.kind_${target.kind === 'http' ? 'http' : 'ssh'}`)} />,
            kind: 'fit', priority: 3, sort: 'kind', by: (target) => target.kind || 'ssh' },
          { id: 'connection', label: t('deploy.connectionColumn'), cell: (target) => <span className="mono">{connection(target)}</span>, title: connection,
            kind: 'text', priority: 2, grow: true, sort: 'connection', by: (target) => (target.kind === 'http' ? target.url : target.host) },
          { id: 'delivery', label: t('deploy.deliveryColumn'), cell: delivery, title: delivery, kind: 'text', priority: 4 },
          { id: 'success', label: t('deploy.lastSuccessColumn'), cell: (target) => (target.last_success_at ? formatDate(target.last_success_at) : '—'),
            kind: 'fit', priority: 3, labelled: true, sort: 'success', by: (target) => (target.last_success_at ? Date.parse(target.last_success_at) : null) },
        ]}
        status={(target) => (
          <span className="row-actions">
            <Pill tone={target.enabled ? 'good' : 'muted'} label={t(target.enabled ? 'common.enabled' : 'common.disabled')} />
            {target.failure_count > 0 && <Pill tone="bad" label={t('deploy.failures', { count: target.failure_count })} />}
          </span>
        )}
        stateRank={(target) => (target.enabled ? 0 : 1)} actions={actions} onOpen={openEdit}
        empty={(
          <EmptyBlock id="deploy" icon="upload" title={t('deploy.noTargets')} text={t('deploy.noTargetsDescription')}
            action={[
              ...(canDeploy ? [{ label: t('deploy.wizard.openSettings'), icon: 'upload', onClick: () => setWizardOpen(true), primary: true, write: false }] : []),
              { label: t('deploy.addTarget'), icon: 'plus', onClick: openCreate, primary: !canDeploy, write: true },
            ]} />
        )} />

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
          onFinish={() => { setWizardResume({}); setWizardOpen(false); load() }} />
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
