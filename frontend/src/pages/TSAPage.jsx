/** Time-stamping (RFC 3161): one service, its sheet (what signs, the policy, how to ask it) and its settings. */
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useSearchParams } from 'react-router'
import { Facts, Section } from '../components/atelier'
import { copyRow, fact } from '../components/atelier/facts'
import { lazyWithRetry } from '../navigation/pages'
import { casService, tsaService } from '../services'
import { dateTimeOf } from './admin/adminDates'
import { ServicePage } from './protocols/ServicePage'
import { Notice } from './protocols/atelierParts'
import { useService } from './protocols/useService'
import { DEFAULT_POLICY_OID } from './tsa/tsaState'

const TsaSettingsView = lazyWithRetry(() => import('./tsa/TsaSettingsView'))

const SETTINGS = '/tsa-config?tab=config'
// The digests a request may carry in its messageImprint (services/tsa_service.py)
const DIGESTS = 'SHA-256, SHA-384, SHA-512'
const read = async () => {
  const [config, stats] = await Promise.all([tsaService.getConfig(), tsaService.getStats()])
  return { config: config.data || {}, stats: stats.data || {} }
}
const lists = async () => {
  const [cas, candidates] = await Promise.all([casService.getAll(), tsaService.getSignerCandidates()])
  return { cas: cas.data || [], candidates: candidates.data || [] }
}

export default function TSAPage() {
  const { t, i18n } = useTranslation()
  const [params, setParams] = useSearchParams()
  const view = params.get('tab') === 'config' ? 'config' : 'sheet'
  const service = useService({ read, lists, settings: view === 'config', failure: 'messages.errors.loadFailed.tsa' })
  const [edits, setEdits] = useState({})
  const { config, stats, cas, candidates, reload } = service

  const url = `${window.location.origin}/tsa`
  const { signer } = config
  // A dedicated certificate signs without a CA of the service
  const signs = config.ca_id || signer?.configured
  // Strict without a dedicated certificate, /tsa refuses every request
  const strict = config.require_dedicated_cert !== false
  const unsigned = strict && !signer?.configured
  const status = config.enabled || config.ca_refid ? {
    enabled: config.enabled, turnOn: SETTINGS, needsCa: signs ? undefined : SETTINGS, address: url,
    needs: unsigned ? { label: t('tsa.needsSigner'), action: t('tsa.signerGenerate'), to: SETTINGS } : undefined,
    authority: config.ca_id ? { name: config.ca_name, to: `/cas?item=${config.ca_id}` } : undefined,
  } : null

  return (
    <ServicePage id="tsa" icon="stamp" title={t('common.tsa')} service={service} view={view} write="write:settings" status={status}
      onView={(v) => setParams(v === 'config' ? { tab: v } : {}, { replace: true })}
      settings={<TsaSettingsView config={config} cas={cas} candidates={candidates} edits={edits} onEdits={setEdits} onSaved={reload} />}
      sheet={<>
        {config.enabled && !strict && !signer?.configured && <Notice tone="warn" role="alert">{t('tsa.caSignerWarning')}</Notice>}
        <Section title={t('tsa.sections.signer')}>
          <Facts items={[
            unsigned ? { label: t('tsa.signingCert'), absent: t('common.none') }
              : { label: t('tsa.signingCert'), value: signer?.configured ? signer.subject || signer.refid : t('tsa.signingCertCa'), long: true },
            signer?.not_after && fact(t('tsa.signerExpires'), dateTimeOf(signer.not_after, i18n?.language || 'en')),
            copyRow(t('tsa.columns.policy'), config.policy_oid || DEFAULT_POLICY_OID),
            [t('tsa.columns.digest'), DIGESTS],
          ]} />
        </Section>
        <Section title={t('protocols.activity')}>
          <Facts items={[[t('tsa.answered'), String(stats.successful || 0)], [t('tsa.refused'), String(stats.failed || 0)]]} />
        </Section>
        <details className="service-more wide">
          <summary>{t('tsa.usage')}</summary>
          <pre className="code-preview">{`# ${t('tsa.usageCreateRequest')}
openssl ts -query -data file.pdf -sha256 -cert -out request.tsq
# ${t('tsa.usageSendRequest')}
curl -X POST -H "Content-Type: application/timestamp-query" --data-binary @request.tsq ${url} -o response.tsr
# ${t('tsa.usageVerify')}
openssl ts -reply -in response.tsr -text`}</pre>
        </details>
      </>} />
  )
}
