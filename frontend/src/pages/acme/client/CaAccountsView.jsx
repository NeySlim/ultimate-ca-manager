/** The accounts UCM holds at outside certificate authorities. */
import { useTranslation } from 'react-i18next'
import { SkeletonPanel } from '../../../components/atelier'
import { useNotification } from '../../../contexts'
import { usePermission } from '../../../hooks'
import { askDeletion } from '../../../lib/confirmDeletion'
import { publicBaseUrl } from '../../../lib/utils'
import { acmeService } from '../../../services'
import { failureText } from '../../../services/connectionTest'
import CaAccountsManager from '../CaAccountsManager'
import { effectiveDnsUpdatePort } from '../dnsUpdatePort'
import { useServiceActions } from '../../protocols/useServiceActions'

export default function CaAccountsView({ data, creating, onCreating }) {
  const { t } = useTranslation()
  const { showSuccess, showError, showConfirm } = useNotification()
  const { canWrite, canDelete } = usePermission()
  const { accounts, settings, loading, reload } = data
  const { run, confirmed } = useServiceActions(reload)
  // The form stays open on a refusal: it is told by the throw
  const save = async (call, done) => {
    try {
      await call()
    } catch (error) {
      showError(failureText(t, error))
      throw error
    }
    showSuccess(t(done))
    reload()
  }
  const register = async (id, email) => {
    try {
      const res = await acmeService.registerCaAccount(id, email)
      showSuccess(res.message || t('acme.caAccountRegistered'))
      reload()
    } catch (error) {
      showError(failureText(t, error) || t('acme.registrationFailed'))
    }
  }
  if (loading && !accounts.length) return <SkeletonPanel label={t('common.loading')} />
  return (
    <CaAccountsManager accounts={accounts} proxyPublicBase={publicBaseUrl(settings.acme_proxy_public_base_url, '/acme/proxy')}
      dnsUpdatePort={effectiveDnsUpdatePort(settings)} accountKeyTypes={settings.account_key_types} canWrite={canWrite('acme')} canDelete={canDelete('acme')} creating={creating} onCreating={onCreating}
      onCreate={(body) => save(() => acmeService.createCaAccount(body), 'acme.caAccountCreated')}
      onUpdate={(id, body) => save(() => acmeService.updateCaAccount(id, body), 'acme.caAccountUpdated')}
      onRegister={register}
      onSetDefault={(id) => run(() => acmeService.setDefaultCaAccount(id), 'acme.caAccountDefaultSet', 'messages.errors.updateFailed.generic')}
      // The account key goes with a deletion
      onDelete={async (id) => await askDeletion(showConfirm, t, 'acmeCaAccount', accounts.find((a) => a.id === id)?.label || `#${id}`)
        && run(() => acmeService.deleteCaAccount(id), 'acme.caAccountDeleted', 'messages.errors.deleteFailed.generic')}
      // Read again after a refusal too: a change the CA did not confirm shows on the account
      onChangeKey={(id, type) => run(() => acmeService.changeCaAccountKey(id, type), 'acme.caAccountKeyChanged', 'acme.caAccountKeyChangeFailed', { anyway: true })}
      // Read again after a refusal too: the CA may have deactivated the account before it
      onDeactivate={async (id) => await confirmed(t('acme.confirmDeactivateCaAccount'), t('acme.deactivateAccountTitle'), t('common.deactivateAccount'))
        && run(() => acmeService.deactivateCaAccount(id), 'acme.caAccountDeactivated', 'acme.accountDeactivationFailed',
          { anyway: true })} />
  )
}
