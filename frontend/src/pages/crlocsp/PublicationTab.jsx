/** How the CRL of an authority is published: automatically or not, its schedule, its delta, where it is deployed. */
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Btn, Facts, Section } from '../../components/atelier'
import { fact } from '../../components/atelier/facts'
import { CRLDeploySection } from '../../components/CRLDeploySection'
import { findAlgorithm } from '../../lib/keyAlgorithms'
import { crlService } from '../../services'
import { dateTimeOf } from '../admin/adminDates'
import { CheckLine, Field, Notice } from '../protocols/atelierParts'
import { crlNumberOf, withKey } from './crlRows'

const VALIDITY = [1, 2, 3, 7, 14, 30, 90, 180, 365, 1095, 1825]
const PUBLISH = [6, 12, 24, 48, 72]
const DELTA = [1, 2, 4, 8, 12, 24]

export default function PublicationTab({ ca, act, write, hasCrl }) {
  const { t, i18n } = useTranslation()
  const locale = i18n?.language || 'en'
  const [generating, setGenerating] = useState(false)
  const toggleAutoRegen = () => act(() => crlService.toggleAutoRegen(ca.id, !ca.cdp_enabled), {
    done: (now) => [now.cdp_enabled ? 'crlOcsp.autoRegenEnabled' : 'crlOcsp.autoRegenDisabled', { name: ca.descr }], failed: 'crlOcsp.toggleAutoRegenFailed', patch: true,
  })
  const toggleDelta = () => act(() => crlService.configureDelta(ca.id, { enabled: !ca.delta_crl_enabled }), {
    done: ca.delta_crl_enabled ? 'crlOcsp.deltaCrlDisabled' : 'crlOcsp.deltaCrlEnabled', failed: 'crlOcsp.deltaCrlToggleFailed',
  })
  const generateDelta = async () => {
    setGenerating(true)
    await act(() => crlService.generateDelta(ca.id), { done: 'crlOcsp.deltaCrlGenerated', failed: 'crlOcsp.deltaCrlGenerateFailed' })
    setGenerating(false)
  }
  const schedule = (patch) => act(() => crlService.configureCrl(ca.id, patch), { done: 'crlOcsp.crlScheduleUpdated', failed: 'crlOcsp.crlScheduleFailed' })
  const deltaEvery = (hours) => act(() => crlService.configureDelta(ca.id, { interval: parseInt(hours, 10) }), { done: 'crlOcsp.deltaIntervalUpdated', failed: 'crlOcsp.deltaIntervalFailed' })

  return (
    <div className="module-detail">
      <Section title={t('crlOcsp.tabs.publication')}>
        <div>
          <CheckLine id="crl-auto-regen" checked={ca.cdp_enabled} disabled={!withKey(ca) || !write} onChange={toggleAutoRegen}>
            {t('crlOcsp.autoRegen')}
          </CheckLine>
          <CheckLine id="crl-delta" checked={ca.delta_crl_enabled} disabled={!withKey(ca) || !ca.cdp_enabled || !write} onChange={toggleDelta}>
            {t('crlOcsp.deltaCrl')}
          </CheckLine>
        </div>
        {ca.has_private_key && (
          <>
            {ca.crl_next_publish && <Facts items={[[t('crlOcsp.nextPublish'), dateTimeOf(ca.crl_next_publish, locale)]]} />}
            <div className="form-fields dock-form">
              <Field label={t('crlOcsp.crlValidity')} id="crl-validity"
                hint={(ca.crl_validity_days || 0) > 365 ? t('crlOcsp.crlValidityOfflineWarning') : undefined}>
                {(p) => (
                  <select {...p} value={ca.crl_validity_days || 7} disabled={!write || undefined}
                    onChange={(e) => schedule({ validity_days: parseInt(e.target.value, 10) })}>
                    {VALIDITY.map((d) => <option key={d} value={d}>{t('crlOcsp.days', { count: d })}</option>)}
                  </select>
                )}
              </Field>
              <Field label={t('crlOcsp.crlPublishInterval')} id="crl-publish-interval">
                {(p) => (
                  <select {...p} value={ca.crl_publish_interval_hours || ''} disabled={!write || undefined}
                    onChange={(e) => schedule({ publish_interval_hours: e.target.value ? parseInt(e.target.value, 10) : null })}>
                    <option value="">{t('crlOcsp.crlPublishAuto')}</option>
                    {PUBLISH.map((h) => <option key={h} value={h}>{t('crlOcsp.hours', { count: h })}</option>)}
                  </select>
                )}
              </Field>
              {/* An ML-DSA authority's key takes no digest, whatever crl_digest says */}
              {ca.crl_digest && findAlgorithm(ca.key_type)?.digest !== null && (
                <Field label={t('crlOcsp.crlDigest')} id="crl-digest">
                  {(p) => (
                    <select {...p} value={ca.crl_digest} disabled={!write || undefined}
                      onChange={(e) => schedule({ digest: e.target.value })}>
                      <option value="sha256">SHA-256</option>
                      <option value="sha384">SHA-384</option>
                      <option value="sha512">SHA-512</option>
                    </select>
                  )}
                </Field>
              )}
            </div>
            {ca.crl_digest_ignored && (
              <Notice id="crl-digest-ignored">
                {t('crlOcsp.crlDigestIgnored', { digest: ca.crl_digest_ignored.toUpperCase() })}{' '}
                <Btn write disabled={!write || undefined} onClick={() => schedule({ digest: null })}>{t('crlOcsp.crlDigestClear')}</Btn>
              </Notice>
            )}
            <p className="muted small">{t('crlOcsp.crlScheduleNote')}</p>
          </>
        )}
      </Section>
      {ca.cdp_enabled && ca.delta_crl_enabled && (
        <Section title={t('crlOcsp.deltaCrlTitle')}>
          {ca.delta_crl && (
            <Facts items={[
              [t('crlOcsp.deltaCrlNumber'), `#${crlNumberOf(ca.delta_crl)}`], [t('crlOcsp.baseCrlNumber'), `#${crlNumberOf(ca.delta_crl, 'base_crl_number')}`],
              [t('crlOcsp.deltaEntries'), String(ca.delta_crl.revoked_count ?? 0)],
              fact(t('crlOcsp.deltaNextUpdate'), dateTimeOf(ca.delta_crl.next_update, locale)),
            ]} />
          )}
          <div className="form-fields dock-form">
            <Field label={t('crlOcsp.deltaInterval')} id="delta-interval">
              {(p) => (
                <select {...p} value={ca.delta_crl_interval || 4} disabled={!write || undefined} onChange={(e) => deltaEvery(e.target.value)}>
                  {DELTA.map((h) => <option key={h} value={h}>{t('crlOcsp.hours', { count: h })}</option>)}
                </select>
              )}
            </Field>
          </div>
          {write && (
            <div className="copy-url">
              <Btn icon="refresh" id="crl-delta-generate" write disabled={generating || undefined} onClick={generateDelta}>
                {generating ? t('common.generating') : t('crlOcsp.generateDelta')}
              </Btn>
            </div>
          )}
        </Section>
      )}
      <CRLDeploySection ca={ca} hasCRL={hasCrl} />
    </div>
  )
}
