import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { ssoService } from '../../../services'
import { useNotification } from '../../../contexts'
import { useInFlight } from '../../../hooks/useInFlight'
import { reportSilentFailure } from '../../../lib/silentFailure'
import { ConfirmModal, Modal } from '../../../components/atelier/Form'
import { ssoTestPassed } from '../sso/ssoTestVerdict'
import SsoProviderForm from '../SsoProviderForm'
import SsoSetupWizard from '../sso/SsoSetupWizard'
import SsoSection from '../SsoSection'

export default function SsoPanel({ hasPermission }) {
  const { t } = useTranslation()
  const { showSuccess, showError } = useNotification()
  const [providers, setProviders] = useState([])
  const [loading, setLoading] = useState(true)
  // An unread list shows no provider: the wizard waits for a good read rather than create a second one
  const [listRead, setListRead] = useState(false)
  const [form, setForm] = useState(null) // { provider } to edit, { type } for a new one
  const [testing, setTesting] = useState(false)
  const [removing, setRemoving] = useState(null)
  const [deleting, runDelete] = useInFlight()
  // The wizard, and where it stood when closed: { type, providerId, step, report, untested… }
  const [wizardOpen, setWizardOpen] = useState(false)
  const [resume, setResume] = useState({})

  const load = useCallback(async () => {
    setLoading(true)
    try {
      setProviders((await ssoService.getProviders()).data || [])
      setListRead(true)
    } catch (error) {
      setListRead(false)
      reportSilentFailure('loadSsoProviders', error)
    } finally { setLoading(false) }
  }, [])
  useEffect(() => { load() }, [load])

  // Resuming keeps where the wizard stood for this provider, else starts at the exchange step
  const openWizard = (type, provider = null) => {
    setResume((r) => {
      if (provider) return Number(r.providerId) === Number(provider.id) ? r : { type, providerId: provider.id, step: 1 }
      return r.type === type && r.providerId == null ? r : { type, step: 0 }
    })
    setWizardOpen(true)
  }
  const closeWizard = () => { setWizardOpen(false); load() }
  // The full form for what the wizard does not carry: the provider it saved, else a new one of the type
  const fullForm = (type, provider) => { closeWizard(); setForm(provider ? { provider } : { type }) }

  const save = async (data) => {
    try {
      if (form.provider) await ssoService.updateProvider(form.provider.id, data)
      else await ssoService.createProvider(data)
      showSuccess(t(form.provider ? 'sso.updateSuccess' : 'sso.createSuccess'))
      setForm(null)
      load()
    } catch (error) { showError(error.message || t('sso.saveFailed')) }
  }
  const remove = () => runDelete(async () => {
    try {
      await ssoService.deleteProvider(removing.id)
      showSuccess(t('sso.deleteSuccess'))
      load()
    } catch (error) { showError(error?.message || t('sso.deleteFailed')) } finally { setRemoving(null) }
  })
  const toggle = async (provider) => {
    try {
      await ssoService.toggleProvider(provider.id)
      showSuccess(t('sso.toggleSuccess', { action: t(provider.enabled ? 'common.disabled' : 'common.enabled').toLowerCase() }))
      load()
    } catch (error) { showError(error?.message || t('sso.toggleFailed')) }
  }
  const test = async (provider) => {
    setTesting(true)
    try {
      const response = await ssoService.testProvider(provider.id)
      if (ssoTestPassed(response)) showSuccess(response.data.message || t('sso.testSuccess'))
      else showError(response?.data?.message || t('sso.testConnectionFailed'))
    } catch (error) { showError(error.message || t('common.dnsProviderTestFailed')) } finally { setTesting(false) }
  }

  return (
    <>
      <SsoSection ssoProviders={providers} ssoLoading={loading} ssoReady={listRead && !loading} ssoTesting={testing} handleSsoWizard={openWizard}
        handleSsoEdit={(provider) => setForm({ provider })} handleSsoToggle={toggle} handleSsoTest={test} setSsoConfirmDelete={setRemoving} hasPermission={hasPermission} />
      <Modal open={Boolean(form)} onClose={() => setForm(null)} title={form?.provider ? t('sso.editProvider') : t('sso.newProvider')} size="lg">
        <SsoProviderForm provider={form?.provider || null} forcedType={form?.type || null} onSave={save} onCancel={() => setForm(null)} />
      </Modal>
      {wizardOpen && (
        <SsoSetupWizard type={resume.type} providers={providers} resume={resume} onResume={(patch) => setResume((r) => ({ ...r, ...patch }))}
          onClose={closeWizard} onFullForm={fullForm} />
      )}
      <ConfirmModal open={Boolean(removing)} onClose={() => setRemoving(null)} onConfirm={remove} title={t('sso.deleteTitle')}
        message={t('sso.deleteConfirm', { name: removing?.name })} confirmLabel={t('common.delete')} variant="danger" loading={deleting} />
    </>
  )
}
