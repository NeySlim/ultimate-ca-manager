/** The settings of the ACME client: what a request starts from, how DNS-01 is checked, its keys and its transport. */
import { useTranslation } from 'react-i18next'
import { SettingsView } from '../../../components/atelier'
import { usePermission } from '../../../hooks'
import { ACME_CLIENT_LABELS, groupedOptions, isBrainpool, isPostQuantum, keyTypeName, listAlgorithms } from '../../../lib/keyAlgorithms'
import { useKeyPlatform } from '../../../lib/policyAlgorithms'
import { Notice, soleLegendsOff } from '../../protocols/atelierParts'
import { accountKeyOptions } from '../accountKeyTypes'
import { useClientSettingsForm } from './useClientSettingsForm'

export default function ClientSettingsView({ settings, onSaved }) {
  const { t } = useTranslation()
  const { canWrite } = usePermission()
  const off = !canWrite('acme')
  const platform = useKeyPlatform()
  const { draft, props } = useClientSettingsForm({ settings, canWrite: !off, onSaved })
  const keys = listAlgorithms({ labels: ACME_CLIENT_LABELS, ...platform })
  // A key this server does not offer (FIPS mode, build without ML-DSA) fails every order: it stays shown until another is picked
  const keyGone = !!draft.key_type && !keys.some((a) => a.label === draft.key_type)

  const sections = [
    {
      id: 'client', label: t('acme.clientSettings'), icon: 'refresh', desc: t('acme.letsEncryptAboutDesc'),
      groups: [{ legend: t('acme.clientSettings'), fields: [
        { key: 'environment', label: t('acme.defaultEnvironment'), hint: t('acme.environmentHelper'), disabled: off,
          options: [['staging', t('acme.environmentStagingOption')], ['production', t('acme.environmentProductionOption')]] },
        { key: 'email', label: t('acme.contactEmail'), hint: t('acme.contactEmailHelper'), type: 'email', disabled: off },
        { key: 'renewal_enabled', label: t('acme.autoRenewal'), checkbox: true, disabled: off },
        { key: 'renewal_days', label: t('acme.renewalDays'), hint: t('acme.renewalDaysHelper'), numeric: true, short: true, disabled: off || !draft.renewal_enabled },
        { key: 'verify_ssl', label: t('sso.verifySsl'), checkbox: true, disabled: off },
      ] }],
      children: draft.verify_ssl === false && <Notice tone="warn">{t('sso.sslWarning')}</Notice>,
    },
    {
      id: 'dns', label: t('acme.dnsSettings'), icon: 'globe',
      groups: [{ legend: t('acme.dnsSettings'), fields: [
        { key: 'dns_propagation_timeout', label: t('acme.dnsPropagationTimeout'), hint: t('acme.dnsPropagationTimeoutHelper'), numeric: true, short: true, disabled: off },
        { key: 'dns_propagation_delay', label: t('acme.dnsPropagationDelay'), hint: t('acme.dnsPropagationDelayHelper'), numeric: true, short: true, disabled: off },
        { key: 'dns01_resolver_mode', label: t('acme.dnsResolverMode'), hint: t('acme.dnsResolverModeHelper'), disabled: off,
          options: [['auto', t('acme.dnsResolverModeAuto')], ['system', t('acme.dnsResolverModeSystem')], ['custom', t('acme.dnsResolverModeCustom')]] },
        ...(draft.dns01_resolver_mode !== 'system' ? [{ key: 'dns01_nameservers', label: t('acme.dnsResolvers'), hint: t('acme.dnsResolversHelper'), placeholder: '10.0.0.53, 127.0.0.1:5353', disabled: off }] : []),
      ] }],
    },
    {
      id: 'keys', label: t('acme.keysAndTransport'), icon: 'key',
      groups: [{ legend: t('acme.keysAndTransport'), fields: [
        { key: 'key_type', label: t('acme.keyType'), disabled: off,
          options: [...groupedOptions(keys, t).map((o) => [o.value, o.label, o.group]), ...(keyGone ? [[draft.key_type, keyTypeName(draft.key_type)]] : [])] },
        { key: 'account_key_type', label: t('acme.accountKeyType'), disabled: off,
          ...(isPostQuantum(draft.account_key_type) ? { hint: t('acme.accountKeyMldsaSupport'), hintMode: 'inline' } : { hint: t('acme.accountKeyTypeHelper') }),
          options: accountKeyOptions(settings.account_key_types, draft.account_key_type, t).map((o) => [o.value, o.label]) },
        { key: 'tls_alpn_port', label: t('acme.tlsAlpnPort'), hint: t('acme.tlsAlpnPortHelper'), numeric: true, short: true, disabled: off },
        { key: 'debug_logging', label: t('acme.debugLogging'), hint: t('acme.debugLoggingDesc'), checkbox: true, disabled: off },
        { key: 'allow_loopback_upstream', label: t('acme.allowLoopbackUpstream'), hint: t('acme.allowLoopbackUpstreamDesc'), checkbox: true, disabled: off },
      ] }],
      children: <>
        {keyGone && <Notice tone="bad" role="alert">{t('acme.keyTypeUnavailable', { keyType: draft.key_type })}</Notice>}
        {isBrainpool(draft.key_type) && <Notice tone="warn" role="note">{t('common.keyGroups.brainpoolWarning')}</Notice>}
      </>,
    },
  ]
  return <SettingsView sections={soleLegendsOff(sections)} {...props} tocLabel={t('protocols.sectionsOf', { name: t('common.acmeClient') })} />
}
