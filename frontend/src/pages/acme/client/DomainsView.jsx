/** The domains the ACME client validates through a DNS provider, and their form. */
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { SkeletonPanel } from '../../../components/atelier'
import { Modal } from '../../../components/atelier/Form'
import { useNotification } from '../../../contexts'
import { usePermission } from '../../../hooks'
import { acmeService, casService } from '../../../services'
import { failureText } from '../../../services/connectionTest'
import DomainForm from '../DomainForm'
import DomainsTab from '../DomainsTab'
import { useServiceActions } from '../../protocols/useServiceActions'

export default function DomainsView({ data, creating, onCreating }) {
  const { t } = useTranslation()
  const { showSuccess, showError } = useNotification()
  const { canWrite, canDelete } = usePermission()
  const { domains, providers, loading, reload } = data
  const [cas, setCas] = useState([])
  const [editing, setEditing] = useState(null)
  const open = creating || Boolean(editing)
  // The authorities are listed by the form alone
  useEffect(() => { if (open) casService.getAll().then((res) => setCas(res.data || [])).catch(() => {}) }, [open])
  const { run, confirmed } = useServiceActions(reload)
  const close = () => { setEditing(null); onCreating(false) }
  const save = async (body) => {
    const saved = editing
      ? await run(() => acmeService.updateDomain(editing.id, body), 'acme.domainUpdatedSuccess', 'acme.domainUpdateFailed')
      : await run(() => acmeService.createDomain(body), 'acme.domainCreatedSuccess', 'acme.domainCreateFailed')
    if (saved) close()
  }
  // True once deleted: the panel closes then, not at the question
  const remove = async (domain) => await confirmed(t('acme.confirmDeleteDomain', { domain: domain.domain }), t('acme.deleteDomain'))
    && run(() => acmeService.deleteDomain(domain.id), 'acme.domainDeletedSuccess', 'messages.errors.deleteFailed.generic')
  const test = async (domain) => {
    try {
      const result = await acmeService.testDomainAccess(domain.domain)
      showSuccess(result.message || t('acme.domainTestSuccess'))
    } catch (error) {
      showError(failureText(t, error) || t('acme.domainTestFailed'))
    }
  }
  if (loading && !domains.length) return <SkeletonPanel label={t('common.loading')} />
  return (
    <>
      <DomainsTab acmeDomains={domains} onAdd={() => onCreating(true)} onEdit={setEditing} onDelete={remove} onTest={test}
        canWrite={canWrite('acme')} canDelete={canDelete('acme')} />
      <Modal open={open} onClose={close} title={t(editing ? 'acme.editDomain' : 'acme.addDomain')} testId="acme-domain-dialog">
        <DomainForm domain={editing} dnsProviders={providers} cas={cas} onSubmit={save} onCancel={close} />
      </Modal>
    </>
  )
}
