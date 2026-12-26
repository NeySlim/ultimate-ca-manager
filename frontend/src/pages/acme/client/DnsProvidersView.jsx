/** The DNS providers that write the DNS-01 records, and their form. */
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { SkeletonPanel } from '../../../components/atelier'
import { Modal } from '../../../components/atelier/Form'
import { useNotification } from '../../../contexts'
import { usePermission } from '../../../hooks'
import { askDeletion } from '../../../lib/confirmDeletion'
import { acmeService } from '../../../services'
import { failureText } from '../../../services/connectionTest'
import DnsProviderForm from '../DnsProviderForm'
import DnsProvidersTab from '../DnsProvidersTab'
import { useServiceActions } from '../../protocols/useServiceActions'

export default function DnsProvidersView({ data, creating, onCreating }) {
  const { t } = useTranslation()
  const { showSuccess, showError, showWarning, showConfirm } = useNotification()
  const { canWrite, canDelete } = usePermission()
  const { providers, loading, reload } = data
  const [types, setTypes] = useState([])
  const [editing, setEditing] = useState(null)
  useEffect(() => { acmeService.getDnsProviderTypes().then((res) => setTypes(res.data || [])).catch(() => {}) }, [])
  const { run } = useServiceActions(reload)
  const close = () => { setEditing(null); onCreating(false) }
  const save = async (body) => {
    const saved = editing
      ? await run(() => acmeService.updateDnsProvider(editing.id, body), 'acme.dnsProviderUpdated', 'messages.errors.saveFailed.generic')
      : await run(() => acmeService.createDnsProvider(body), 'acme.dnsProviderCreated', 'messages.errors.saveFailed.generic')
    if (saved) close()
  }
  const test = async (provider) => {
    try {
      const result = await acmeService.testDnsProvider(provider.id)
      if (result.data?.success) showSuccess(t('acme.dnsProviderTestSuccess'))
      else showWarning(result.data?.message || result.message || t('common.dnsProviderTestFailed'))
    } catch (error) {
      showError(failureText(t, error) || t('common.dnsProviderTestFailed'))
    }
  }
  // True once deleted: the panel closes then, not at the question
  const remove = async (provider) => await askDeletion(showConfirm, t, 'dnsProvider', provider.name)
    && run(() => acmeService.deleteDnsProvider(provider.id), 'acme.dnsProviderDeleted', 'messages.errors.deleteFailed.generic')
  if (loading && !providers.length) return <SkeletonPanel label={t('common.loading')} />
  return (
    <>
      <DnsProvidersTab dnsProviders={providers} providerTypes={types} onAddProvider={() => onCreating(true)} onEditProvider={setEditing}
        onTestProvider={test} onDeleteProvider={remove} canWrite={canWrite('acme')} canDelete={canDelete('acme')} />
      <Modal open={creating || Boolean(editing)} onClose={close} title={t(editing ? 'acme.editDnsProvider' : 'common.addDnsProvider')} testId="acme-dns-dialog">
        <DnsProviderForm provider={editing} providerTypes={types} onSubmit={save} onCancel={close} />
      </Modal>
    </>
  )
}
