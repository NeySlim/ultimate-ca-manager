/** EST: one service, its sheet (authentication, validity, addresses, CA labels) and its settings. */
import { useTranslation } from 'react-i18next'
import { useSearchParams } from 'react-router'
import { Facts, Section } from '../components/atelier'
import { copyRow, yesNoState } from '../components/atelier/facts'
import { durationWords } from '../lib/duration'
import { lazyWithRetry } from '../navigation/pages'
import { casService, estService } from '../services'
import { ServicePage } from './protocols/ServicePage'
import { useService } from './protocols/useService'
import { titleKey } from '../navigation/registry'

const EstSettingsView = lazyWithRetry(() => import('./est/EstSettingsView'))

const OPERATIONS = ['cacerts', 'simpleenroll', 'simplereenroll', 'csrattrs', 'serverkeygen']
const SETTINGS = '/est-config?tab=config'
const read = async () => {
  const [config, stats] = await Promise.all([estService.getConfig(), estService.getStats()])
  return { config: config.data || {}, stats: stats.data || {} }
}
const lists = async () => ({ cas: (await casService.getAll()).data || [] })

export default function ESTPage() {
  const { t } = useTranslation()
  const [params, setParams] = useSearchParams()
  const view = params.get('tab') === 'config' ? 'config' : 'sheet'
  const service = useService({ read, lists, settings: view === 'config', failure: 'messages.errors.loadFailed.est' })
  const { config, stats, cas, reload } = service

  const base = `${window.location.origin}/.well-known/est`
  const labels = Object.entries(config.labels || {})
  const served = config.ca_id || labels.length > 0
  const status = config.enabled || served ? {
    enabled: config.enabled, turnOn: SETTINGS, needsCa: served ? undefined : SETTINGS,
    authority: config.ca_id ? { name: config.ca_name, to: `/cas?item=${config.ca_id}` } : undefined,
    address: config.ca_id ? base : undefined,
  } : null

  return (
    <ServicePage id="est" icon="plug" title={t(titleKey('est'))} service={service} view={view} write="write:est" status={status}
      onView={(v) => setParams(v === 'config' ? { tab: v } : {}, { replace: true })}
      settings={<EstSettingsView config={config} cas={cas} onSaved={reload} />}
      sheet={<>
        <Section title={t('est.sections.enrollment')}>
          <Facts items={[
            [t('est.columns.auth'), t(config.username && config.password_set ? 'est.auth.certOrPassword' : 'est.auth.cert')],
            [t('est.certificateNames'), t(config.certificate_names === 'any' ? 'est.namesAny' : 'est.namesOwn')],
            [t('est.validityDays'), config.validity_seconds ? durationWords(config.validity_seconds, t) : t('time.long.days', { count: config.validity_days })],
            { label: t('est.responseIncludeChain'), state: yesNoState(t, config.response_include_chain) },
          ]} />
        </Section>
        <Section title={t('protocols.activity')}>
          <Facts items={[[t('est.issued'), String(stats.successful || 0)], [t('est.refused'), String(stats.failed || 0)]]} />
        </Section>
        {labels.length > 0 && (
          <Section title={t('est.labels')} className="wide">
            <Facts items={labels.map(([label, ca]) => ({ ...copyRow(label, `${base}/${label}`, 'url'), sub: ca?.ca_name || undefined }))} />
          </Section>
        )}
        {served && (
          <details className="service-more wide">
            <summary>{t('est.operations')}</summary>
            {[...(config.ca_id ? [['', t('est.defaultEndpoint')]] : []), ...labels.map(([label]) => [`/${label}`, label])].map(([path, name]) => (
              <Section key={path} title={name}><Facts items={OPERATIONS.map((op) => copyRow(t(`est.${op}`), `${base}${path}/${op}`, 'url'))} /></Section>
            ))}
          </details>
        )}
      </>} />
  )
}
