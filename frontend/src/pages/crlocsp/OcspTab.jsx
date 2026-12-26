/** The OCSP responder of an authority: on or off, its address, and the delegated certificate that signs for the CA. */
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Btn, Facts, RecordList, RecordRow, Section } from '../../components/atelier'
import { copyRow } from '../../components/atelier/facts'
import { useNotification } from '../../contexts'
import { usePermission } from '../../hooks'
import { casService, crlService } from '../../services'
import { dateTimeOf } from '../admin/adminDates'
import { CheckLine, Field } from '../protocols/atelierParts'
import { ocspState, withKey } from './crlRows'

export default function OcspTab({ ca, act, write, stats, responder, onResponder }) {
  const { t, i18n } = useTranslation()
  const locale = i18n?.language || 'en'
  const { showConfirm } = useNotification()
  const { canWrite } = usePermission()
  const writeCas = canWrite('cas')
  const [eligible, setEligible] = useState(null)
  const [searching, setSearching] = useState(false)
  const toggle = () => act(() => casService.update(ca.id, { ocsp_enabled: !ca.ocsp_enabled }), {
    done: [ca.ocsp_enabled ? 'crlOcsp.ocspDisabled' : 'crlOcsp.ocspEnabled', { name: ca.descr }], failed: 'crlOcsp.toggleOcspFailed', patch: true,
  })
  const findEligible = async () => {
    setSearching(true)
    setEligible((await crlService.getEligibleOcspResponders(ca.id).catch(() => null))?.data || [])
    setSearching(false)
  }
  const assign = async (certId) => {
    if (!await act(() => crlService.setOcspResponder(ca.id, certId), { done: 'crlOcsp.delegatedResponderSet', failed: 'crlOcsp.delegatedResponderFailed' })) return
    onResponder((await crlService.getOcspResponder(ca.id).catch(() => null))?.data?.responder || null)
  }
  const handleRemoveResponder = async () => {
    // Live OCSP answers change signer the moment this lands
    const confirmed = await showConfirm(t('crlOcsp.removeResponderConfirm', { name: ca.descr || ca.name || '' }), {
      title: t('crlOcsp.removeResponder'), confirmText: t('common.remove'), variant: 'danger',
    })
    if (!confirmed) return
    if (await act(() => crlService.removeOcspResponder(ca.id), { done: 'crlOcsp.delegatedResponderRemoved', failed: 'crlOcsp.delegatedResponderRemoveFailed' })) onResponder(null)
  }

  return (
    <div className="module-detail">
      <Section title={t('crlOcsp.ocspConfig')}>
        <div>
          <CheckLine id="crl-ocsp" checked={ca.ocsp_enabled} disabled={!withKey(ca) || !write} onChange={toggle}>
            {t('crlOcsp.ocspResponderOf')}
          </CheckLine>
        </div>
        <Facts items={[
          { label: t('atelier.state'), state: ocspState(t, ca) },
          ca.ocsp_enabled && (ca.ocsp_urls || []).length > 0 && copyRow('URL', ca.ocsp_urls[0], 'url', { copyLabel: 'OCSP' }),
          [t('crlOcsp.totalRequests'), String(stats.total_requests || 0)],
          [t('crlOcsp.cacheHits'), String(stats.cache_hits || 0)],
        ]} />
        <p className="muted small">{t('crlOcsp.statsAllAuthorities')}</p>
      </Section>
      <Section title={t('crlOcsp.delegatedResponder')}>
        <p className="muted small">{t('crlOcsp.delegatedResponderDescription')}</p>
        {responder ? (
          <RecordList>
            <RecordRow title={responder.common_name}
              meta={`${t('crlOcsp.serial', { serial: responder.serial_number })} · ${t('common.expires')} ${dateTimeOf(responder.valid_to, locale)}`}
              action={writeCas && <Btn tone="danger" icon="block" id="crl-responder-remove" onClick={handleRemoveResponder}>{t('crlOcsp.removeResponder')}</Btn>} />
          </RecordList>
        ) : (
          <>
            <p className="muted small">{t('crlOcsp.delegatedResponderNone')}</p>
            {writeCas && (eligible === null ? (
              <div className="copy-url"><Btn icon="key" id="crl-responder-load" write disabled={searching || undefined} onClick={findEligible}>{t('crlOcsp.selectResponder')}</Btn></div>
            ) : eligible.length ? (
              <div className="form-fields">
                <Field label={t('crlOcsp.selectResponder')} id="crl-responder" full>
                  {(p) => (
                    <select {...p} defaultValue="" onChange={(e) => e.target.value && assign(parseInt(e.target.value, 10))}>
                      <option value="" disabled>{t('crlOcsp.selectResponder')}</option>
                      {eligible.map((c) => <option key={c.id} value={c.id}>{c.common_name} ({t('crlOcsp.serial', { serial: c.serial_number })})</option>)}
                    </select>
                  )}
                </Field>
              </div>
            ) : <p className="muted small">{t('crlOcsp.noEligibleResponders')}</p>)}
          </>
        )}
      </Section>
    </div>
  )
}
