/** The domains of the ACME server, each with the authority and the approval of its orders, and their form. */
import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { SkeletonPanel } from '../../../components/atelier'
import { Modal } from '../../../components/atelier/Form'
import { usePermission } from '../../../hooks'
import { acmeService, casService } from '../../../services'
import LocalDomainForm from '../LocalDomainForm'
import LocalDomainsTab from '../LocalDomainsTab'
import { useServiceActions } from '../../protocols/useServiceActions'

export default function LocalDomainsView({ creating, onCreating, onTotal }) {
  const { t } = useTranslation()
  const { canWrite, canDelete } = usePermission()
  const [domains, setDomains] = useState(null)
  const [cas, setCas] = useState([])
  const [editing, setEditing] = useState(null)
  const load = useCallback(async () => {
    const res = await acmeService.getLocalDomains().catch(() => null)
    const rows = res?.data || []
    setDomains(rows)
    onTotal?.(rows.length)
  }, []) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { load() }, [load])
  const open = creating || Boolean(editing)
  // The authorities are listed by the form alone
  useEffect(() => { if (open) casService.getAll().then((res) => setCas(res.data || [])).catch(() => {}) }, [open])

  const { run, confirmed } = useServiceActions(load)
  const close = () => { setEditing(null); onCreating(false) }
  const save = async (data) => {
    const saved = editing
      ? await run(() => acmeService.updateLocalDomain(editing.id, data), 'acme.domainUpdatedSuccess', 'acme.domainUpdateFailed')
      : await run(() => acmeService.createLocalDomain(data), 'acme.domainCreatedSuccess', 'acme.domainCreateFailed')
    if (saved) close()
  }
  // True once deleted: the panel closes then, not at the question
  const remove = async (domain) => await confirmed(t('acme.confirmDeleteDomain', { domain: domain.domain }), t('acme.deleteDomain'))
    && run(() => acmeService.deleteLocalDomain(domain.id), 'acme.domainDeletedSuccess', 'messages.errors.deleteFailed.generic')
  if (!domains) return <SkeletonPanel label={t('common.loading')} />
  return (
    <>
      <LocalDomainsTab localDomains={domains} onAdd={() => onCreating(true)} onEdit={setEditing} onDelete={remove}
        canWrite={canWrite('acme')} canDelete={canDelete('acme')} />
      <Modal open={open} onClose={close} title={t(editing ? 'acme.editDomain' : 'acme.addDomain')} size="sm" testId="acme-local-domain-dialog">
        <LocalDomainForm domain={editing} cas={cas} onSubmit={save} onCancel={close} />
      </Modal>
    </>
  )
}
