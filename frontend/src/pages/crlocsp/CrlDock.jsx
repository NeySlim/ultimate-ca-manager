/** The detail of an authority's CRL and OCSP: its state, its publication, its responder, what certificates carry. */
import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Btn, Dock, DockBody, Facts, Section } from '../../components/atelier'
import { fact } from '../../components/atelier/facts'
import { useNotification } from '../../contexts'
import { usePermission } from '../../hooks'
import { reportFailure } from '../../lib/cabfReport'
import { downloadBlob } from '../../lib/utils'
import { crlService } from '../../services'
import { dateTimeOf } from '../admin/adminDates'
import { crlState } from '../protocols/protocolStates'
import DistributionTab from './DistributionTab'
import OcspTab from './OcspTab'
import PublicationTab from './PublicationTab'
import UnlistedNotice from './UnlistedNotice'
import CrlPill from './CrlPill'
import { crlNumberText, nameOf, ocspState, withKey } from './crlRows'

/** `onPatch(id, values)`: what the server answered of the authority; `reload` reads the list again. */
export default function CrlDock({ ca: open, section, onSection, onClose, stats, onPatch, reload }) {
  const { t, i18n } = useTranslation()
  const locale = i18n?.language || 'en'
  const { showSuccess, showError, showWarning, showConfirm } = useNotification()
  const { canWrite } = usePermission()
  const write = canWrite('crl')
  const [crl, setCrl] = useState(null)
  const [responder, setResponder] = useState(null)
  const [regenerating, setRegenerating] = useState(false)

  // An answer that comes once another authority is open is not that one's
  const shown = useRef(open.id)
  shown.current = open.id
  const hold = (id, now) => { if (shown.current === id) setCrl(now || null) }
  const readCrl = () => crlService.getForCA(open.id).then((res) => hold(open.id, res.data)).catch(() => hold(open.id, null))
  // Read once the authority opens, by a click or by the URL
  useEffect(() => {
    let live = true
    setCrl(null)
    setResponder(null)
    crlService.getForCA(open.id).then((res) => live && setCrl(res.data || null)).catch(() => {})
    crlService.getOcspResponder(open.id).then((res) => live && setResponder(res.data?.responder || null)).catch(() => {})
    return () => { live = false }
  }, [open.id])

  /** One change of this authority: its success said, its refusal reported with the violations it lists; null then. */
  const act = async (call, { done, failed, patch }) => {
    try {
      const answer = await call()
      const now = answer?.data || answer || {}
      showSuccess(t(...[].concat(typeof done === 'function' ? done(now) : done)))
      if (patch) onPatch(open.id, now)
      await reload()
      return now
    } catch (error) {
      reportFailure(error, t(failed), { showError, showConfirm }, t)
      return null
    }
  }
  const regenerate = async () => {
    setRegenerating(true)
    if (await act(() => crlService.regenerate(open.id), { done: 'messages.success.crl.generated', failed: 'messages.errors.loadFailed.crl' })) readCrl()
    setRegenerating(false)
  }

  // The CRL in force, read at the click: another may have been published since the panel opened
  const download = async () => {
    try {
      const now = (await crlService.getForCA(open.id)).data
      hold(open.id, now)
      if (now?.crl_pem) downloadBlob(new Blob([now.crl_pem], { type: 'application/x-pem-file' }), `${open.descr || 'crl'}.crl`)
      else {
        showWarning(t('crlOcsp.summaryNone'))
        reload()
      }
    } catch (error) {
      showError(error.message || t('messages.errors.loadFailed.crl'))
    }
  }

  const name = nameOf(open)
  const pill = <CrlPill ca={open} />
  const number = open.has_crl ? crlNumberText(t, open) : t('crlOcsp.noCRL')
  const numbered = open.crl_number != null
  const state = crlState(open)
  const count = open.revoked_count || 0
  const revoked = numbered ? t('crlOcsp.summaryRevoked', { count, number: open.crl_number })
    : `${t('table.filterChip', { label: t('crlOcsp.revokedCount'), value: count })}.`
  const summary = state === 'none' ? t('crlOcsp.summaryNone') : state === 'current' ? revoked : `${revoked} ${t(`crlOcsp.summary.${state}`)}`
  // Another authority starts its forms afresh
  const tab = { key: open.id, ca: open, act, write }
  return (
    <Dock label={t('atelier.detailOf', { name: t('shell.moduleLabel.crlOcsp') })} tabsLabel={t('atelier.openItem')} activeKey={open.id}
      tabs={[{ key: open.id, title: name, icon: 'crl' }]} onClose={onClose}>
      <DockBody icon="crl" title={name} badge={pill} section={section} onSection={onSection}
        sectionsLabel={t('atelier.sectionsOf', { name })}
        sections={[['overview', t('atelier.overview')], ['publication', t('crlOcsp.tabs.publication')], ['ocsp', 'OCSP'], ['distribution', t('crlOcsp.cdpNote')]]}
        actions={<>
          {write && withKey(open) && (
            <Btn icon="refresh" id="crl-regenerate" write disabled={regenerating || undefined} onClick={regenerate}>
              {regenerating ? t('crlOcsp.regenerating') : t('crlOcsp.regenerateCRL')}
            </Btn>
          )}
          {crl?.crl_pem && (
            <Btn icon="download" id="crl-download" onClick={download}>{t('common.download')}</Btn>
          )}
        </>}>
        {section === 'overview' && (
          <div className="module-detail">
            {state === 'incomplete' && <UnlistedNotice ca={open} reload={reload} />}
            <Section title={t('atelier.properties')}>
              <Facts items={[
                numbered ? ['CRL', number] : { label: 'CRL', absent: number },
                fact(t('crlOcsp.columns.published'), dateTimeOf(open.crl_updated, locale)), fact(t('crlOcsp.nextUpdate'), dateTimeOf(open.crl_next_update, locale)),
                { label: 'OCSP', state: ocspState(t, open) }, [t('atelier.state'), pill],
                fact(t('crlOcsp.revokedCount'), open.has_crl ? String(open.revoked_count || 0) : null),
              ]} />
            </Section>
            {state !== 'incomplete' && <Section title={t('atelier.summary')}><p className="summary">{summary}</p></Section>}
          </div>
        )}
        {section === 'publication' && state === 'incomplete' && <UnlistedNotice ca={open} reload={reload} />}
        {section === 'publication' && <PublicationTab {...tab} hasCrl={!!crl} />}
        {section === 'ocsp' && <OcspTab {...tab} stats={stats} responder={responder} onResponder={setResponder} />}
        {section === 'distribution' && <DistributionTab {...tab} />}
      </DockBody>
    </Dock>
  )
}
