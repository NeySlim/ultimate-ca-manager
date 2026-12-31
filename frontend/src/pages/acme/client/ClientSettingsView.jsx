/** The settings of the ACME client: what a request starts from, how DNS-01 is checked, its keys and its transport. */
import { useTranslation } from 'react-i18next'
import { SettingsView } from '../../../components/atelier'
import { usePermission } from '../../../hooks'
import { ACME_CLIENT_LABELS, groupedOptions, isBrainpool, listAlgorithms } from '../../../lib/keyAlgorithms'
import { useKeyPlatform } from '../../../lib/policyAlgorithms'
import { Notice, soleLegendsOff } from '../../protocols/atelierParts'
import { useClientSettingsForm } from './useClientSettingsForm'

export default function ClientSettingsView({ settings, onSaved }) {
  const { t } = useTranslation()
  const { canWrite } = usePermission()
  const off = !canWrite('acme')
  const platform = useKeyPlatform()
  const { draft, props } = useClientSettingsForm({ settings, canWrite: !off, onSaved })
  const keys = listAlgorithms({ labels: ACME_CLIENT_LABELS, ...platform })
  // A saved key this server no longer offers (FIPS mode, build without ML-DSA) fails every order
  const keyGone = !!settings.key_type && !keys.some((a) => a.label === settings.key_type)

  const sections = [
    {
      id: 'client', label: t('acme.clientSettings'), icon: 'refresh', desc: t('acme.letsEncryptAboutDesc'),
      groups: [{ legend: t('acme.clientSettings'), fields: [
        { key: 'environment', label: t('acme.defaultEnvironment'), hint: t('acme.environmentHelper'), disabled: off,
          options: [['staging', t('acme.environmentStagingOption')], ['production', t('acme.environmentProductionOption')]] },
        { key: 'email', label: t('acme.contactEmail'), hint: t('acme.contactEmailHelper'), type: 'email', disabled: off },
        { key: 'renewal_enabled', label: t('acme.autoRenewal'), hint: t('acme.autoRenewalDesc'), checkbox: true, disabled: off },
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
        { key: 'key_type', label: t('acme.keyType'), hint: t('acme.keyTypeHelper'), disabled: off,
          options: groupedOptions(keys, t).map((o) => [o.value, o.label, o.group]) },
        { key: 'account_key_type', label: t('acme.accountKeyType'), hint: t('acme.accountKeyTypeHelper'), disabled: off,
          options: [['ES256', 'ECDSA P-256 (ES256)'], ['ES384', 'ECDSA P-384 (ES384)'], ['RS256', 'RSA 2048 (RS256)']] },
        { key: 'tls_alpn_port', label: t('acme.tlsAlpnPort'), hint: t('acme.tlsAlpnPortHelper'), numeric: true, short: true, disabled: off },
        { key: 'debug_logging', label: t('acme.debugLogging'), hint: t('acme.debugLoggingDesc'), checkbox: true, disabled: off },
        { key: 'allow_loopback_upstream', label: t('acme.allowLoopbackUpstream'), hint: t('acme.allowLoopbackUpstreamDesc'), checkbox: true, disabled: off },
      ] }],
      children: <>
        {keyGone && <Notice tone="bad" role="alert">{t('acme.keyTypeUnavailable', { keyType: settings.key_type })}</Notice>}
        {isBrainpool(draft.key_type) && <Notice tone="warn" role="note">{t('common.keyGroups.brainpoolWarning')}</Notice>}
      </>,
    },
  ]
  return <SettingsView sections={soleLegendsOff(sections)} {...props} tocLabel={t('protocols.sectionsOf', { name: t('common.acmeClient') })} />
}
