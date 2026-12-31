/**
 * The ACME proxy: the CA account behind it, its test and registration, the addresses given to the clients, and the
 * port that takes their DNS updates. Not set up yet, the assistant comes first and the form stays one click away.
 */
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Btn, EmptyBlock, Facts, SettingsView, TextLines } from '../../../components/atelier'
import { copyRow } from '../../../components/atelier/facts'
import { useNotification } from '../../../contexts'
import { usePermission } from '../../../hooks'
import { publicBaseUrl } from '../../../lib/utils'
import { acmeService } from '../../../services'
import { failureText } from '../../../services/connectionTest'
import DnsUpdatePortField from '../DnsUpdatePortField'
import { certbotCommand } from '../proxySnippets'
import { useServiceActions } from '../../protocols/useServiceActions'
import { Field, Notice, soleLegendsOff } from '../../protocols/atelierParts'
import { proxyAccount, proxyDirectoryUrl, proxyIsUnset } from '../proxySetup'
import { useClientSettingsForm } from './useClientSettingsForm'

export default function ProxyView({ data, onSetup, setupDisabled = false }) {
  const { t } = useTranslation()
  const { showConfirm, showError } = useNotification()
  const permission = usePermission()
  const canWrite = permission.canWrite('acme')
  const { settings: read, accounts, reload } = data
  const [byHand, setByHand] = useState(false)
  const [email, setEmail] = useState('')
  const [testing, setTesting] = useState(false)
  const [result, setResult] = useState(null)
  // The port is read at start: the answer of a save says whether a restart is due, and stays past the reload
  const [restartRequired, setRestartRequired] = useState(false)
  const { saved, draft, errors, change, props } = useClientSettingsForm({
    settings: read, proxy: true, canWrite,
    onSaved: (answer, changed) => {
      setResult(null)
      if (changed.includes('dns_update_port')) setRestartRequired(!!answer.restart_required)
      return reload()
    },
  })
  // The account saved, which the test and the registration act on
  const settings = { ...read, proxy_acme_account_id: Number(saved.proxy_acme_account_id) || null }
  const { run } = useServiceActions(reload)

  if (canWrite && proxyIsUnset(settings, accounts) && !byHand) {
    return (
      <EmptyBlock id="acme-proxy" icon="server" title={t('acme.acmeProxy')} text={t('acme.proxyWizard.unsetHint')} action={[
        { label: t('acme.proxyWizard.open'), icon: 'settings', onClick: onSetup, primary: true, write: false, disabled: setupDisabled },
        { label: t('acme.proxyByHand'), onClick: () => setByHand(true) },
      ]} />
    )
  }

  const accountId = settings.proxy_acme_account_id ?? null
  const selected = proxyAccount(settings, accounts)
  const registered = accountId != null && selected?.is_registered
  const base = publicBaseUrl(settings.acme_proxy_public_base_url, '/acme/proxy')
  const directoryUrl = proxyDirectoryUrl(base, selected)
  const published = accounts.filter((a) => a.proxy_enabled && a.proxy_slug)

  const register = () => {
    const address = (email || selected?.email || '').trim()
    if (!address) { showError(t('messages.errors.validation.requiredField')); return }
    run(() => acmeService.registerProxy(address, accountId), 'acme.proxyRegisteredSuccess', 'acme.proxyRegistrationFailed')
  }
  const unregister = async () => {
    if (await showConfirm(t('acme.confirmUnregisterProxy'))) run(() => acmeService.unregisterProxy(accountId), 'acme.proxyUnregisteredSuccess', 'acme.proxyUnregistrationFailed')
  }
  const reset = async () => {
    if (await showConfirm(t('acme.resetAccountConfirm'))) run(() => acmeService.updateClientSettings({ reset_proxy_account: true }), 'acme.resetAccountSuccess', 'messages.errors.updateFailed.settings')
  }
  const test = async () => {
    setTesting(true)
    setResult(null)
    try {
      const res = await acmeService.testProxyConnection({ acmeAccountId: accountId })
      setResult(res.data || res)
    } catch (error) {
      setResult({ connected: false, error: failureText(t, error) })
    } finally {
      setTesting(false)
    }
  }

  const sections = [
    {
      id: 'proxy', label: t('acme.acmeProxy'), icon: 'server', desc: t('acme.proxyUpstreamCAAccountHelper'),
      groups: [{ legend: t('acme.acmeProxy'), fields: [
        { key: 'proxy_acme_account_id', label: t('acme.proxyUpstreamCAAccount'), disabled: !canWrite || accounts.length === 0,
          hint: accounts.length === 0 ? t('acme.proxyNoCaAccounts') : selected?.directory_url,
          options: [['', t('acme.proxySelectCaAccount')], ...accounts.map((a) => [String(a.id),
            `${a.label}${a.is_default ? ` (${t('common.default')})` : ''}${a.is_registered ? '' : `: ${t('acme.notRegistered')}`}`])] },
        { key: 'proxy_verify_ssl', label: t('sso.verifySsl'), checkbox: true, disabled: !canWrite },
        { key: 'proxy_prune_replaced_certificates', label: t('acme.proxyPruneReplacedCertificates'), hint: t('acme.proxyPruneReplacedCertificatesDesc'), checkbox: true, disabled: !canWrite },
      ] }],
      children: (
        <div className="acme-proxy">
          {draft.proxy_verify_ssl === false && <Notice tone="warn">{t('sso.sslWarning')}</Notice>}
          {registered ? (
            <Notice icon="check">
              <strong>{t('acme.upstreamAccountRegistered')}</strong>{' '}
              <span className="mono">{settings.proxy_account_url || selected.account_url || t('acme.accountRegistered')}</span>{' '}
              ({selected.label}, {selected.email})
            </Notice>
          ) : accountId != null && <Notice>{t('acme.willAutoRegister')}</Notice>}
          <div className="settings-test">
            <Btn icon="send" id="acme-proxy-test" disabled={testing || accountId == null || !canWrite || undefined} onClick={test}>{t('acme.testConnection')}</Btn>
            {result && (
              <p className={`test-result ${result.connected ? 'good' : 'bad'}`} role="status">
                <span>{result.connected
                  ? `${result.ca_name || t('common.connected')}${result.eab_required ? ` (${t('acme.eabRequired')})` : ''}`
                  : result.error || t('acme.connectionFailed')}</span>
              </p>
            )}
          </div>
          {canWrite && registered && (
            <div className="copy-url">
              <Btn icon="refresh" write onClick={reset}>{t('acme.resetAccount')}</Btn>{' '}
              <Btn icon="block" write onClick={unregister}>{t('acme.unregisterProxy')}</Btn>
            </div>
          )}
          {canWrite && accountId != null && !registered && (
            <>
              <Field label={t('common.emailAddress')} hint={t('common.emailRequired')} id="acme-proxy-email">
                {(p) => <input {...p} type="email" value={email || selected?.email || ''} placeholder={t('acme.emailPlaceholder')} onChange={(e) => setEmail(e.target.value)} />}
              </Field>
              <div className="copy-url"><Btn icon="key" write disabled={(!email && !selected?.email) || undefined} onClick={register}>{t('acme.registerAccount')}</Btn></div>
            </>
          )}
          <Facts items={[
            copyRow(t('acme.proxyPathUrl'), directoryUrl, 'url'),
            !selected?.proxy_enabled && copyRow(t('acme.proxyDefaultUrl'), `${base}/directory`, 'url'),
            ...published.map((a) => copyRow(a.label, `${base}/${a.proxy_slug}/directory`, 'url', { key: a.id })),
          ]} />
          <h3 className="section-title acme-usage-title">{t('acme.proxyUsage')}</h3>
          <pre className="code-preview">{certbotCommand({ directoryUrl, domain: 'subdomain.example.com', email: 'you@example.com' })}</pre>
          <TextLines className="muted small acme-usage-note" text={t('acme.proxyUsageNote')} />
        </div>
      ),
    },
    {
      id: 'dnsupdate', label: t('acme.dnsUpdate.portLabel'), icon: 'plug', desc: t('acme.dnsUpdate.portHelper'), groups: [],
      children: (
        <fieldset className="settings-group" aria-label={t('acme.dnsUpdate.portLabel')}>
          <DnsUpdatePortField clientSettings={settings} canWrite={canWrite} value={draft.dns_update_port} error={errors.dns_update_port}
            restartRequired={restartRequired} onChange={(v) => change('dns_update_port', v)} />
        </fieldset>
      ),
    },
  ]
  return <SettingsView sections={soleLegendsOff(sections)} {...props} tocLabel={t('protocols.sectionsOf', { name: t('acme.acmeProxy') })} />
}
