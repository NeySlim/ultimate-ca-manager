/**
 * The certificates a renewal in place replaced: listed on the current one, each opening like any other
 * certificate (its export, its key, its revocation); on a replaced one, which certificate took its place.
 */
import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Icon, RecordList, RecordRow, RowAction } from '../../../components/atelier'
import { Breakable } from '../../../components/atelier/Breakable'
import { useNotification } from '../../../contexts/NotificationContext'
import { usePermission } from '../../../hooks'
import { useCertificateCaId } from '../../../hooks/useCertificateCa'
import { certificatesService } from '../../../services/certificates.service'
import { serialHex } from '../../../lib/certificateDetail'
import { previousVersionState, revocationPlanned } from '../../../lib/previousVersions'
import { formatDate } from '../../../lib/utils'

const P = 'previousVersions.'

/** Keeping a version whose revocation is planned: `keep(version)`, null for whoever may not write it. */
function useKeep(cert, onKept) {
  const { t } = useTranslation()
  const { showSuccess, showError } = useNotification()
  const { hasPermission, canAny, canOnCa } = usePermission()
  const scoped = typeof canOnCa === 'function' && !hasPermission('write:certificates') && canAny?.('write:certificates')
  const caId = useCertificateCaId(cert, scoped)
  if (!(scoped ? canOnCa('write:certificates', caId) : hasPermission('write:certificates'))) return null
  return async (version) => {
    try {
      const res = await certificatesService.cancelPlannedRevocation(version.id)
      showSuccess(t(`${P}kept`))
      onKept(res?.data)
    } catch (err) {
      showError(err?.message || t('common.operationFailed'))
    }
  }
}

/** On a replaced certificate, first thing said: of which one it is a previous version, and what is planned. */
export function PreviousVersionNotice(props) {
  const { t } = useTranslation()
  if (props.cert.version_of_id != null) return <VersionNotice {...props} />
  // Replaced by an enrolment, which made a certificate of its own: its state alone would read « Valid »
  return props.cert.archived ? <div className="notice" data-testid="replaced-notice"><Icon name="archive" /><span>{t('certificates.archivedMark')}</span></div> : null
}

function VersionNotice({ cert, onOpen, onChanged }) {
  const { t } = useTranslation()
  const keep = useKeep(cert, (kept) => onChanged?.({ ...cert, ...kept }))
  const current = cert.current_version
  return (
    <div className="notice" data-testid="previous-version-notice"><Icon name="archive" />
      <span>
        {t(`${P}of`, { name: current?.common_name || current?.descr || `#${cert.version_of_id}`, date: formatDate(cert.replaced_at) })}
        {' '}{previousVersionState(cert, t)}.
        <span className="notice-actions">
          {current && <button type="button" className="text-link" data-current-version={current.id} onClick={() => onOpen?.(current.id)}>{t(`${P}openCurrent`)}</button>}
          {keep && revocationPlanned(cert) && <button type="button" className="text-link" data-write="" onClick={() => keep(cert)}>{t(`${P}keep`)}</button>}
        </span>
      </span>
    </div>
  )
}

export const PreviousVersions = (props) => (props.cert.previous_versions?.total ? <VersionList {...props} /> : null)

function VersionList({ cert, onOpen }) {
  const { t } = useTranslation()
  const [versions, setVersions] = useState(null)
  const [failed, setFailed] = useState(false)
  const load = useCallback(() => certificatesService.getVersions(cert.id)
    .then((res) => { setVersions(res?.data || []); setFailed(false) }, () => setFailed(true)), [cert.id])
  useEffect(() => { load() }, [load, cert.renewed_at])
  const keep = useKeep(cert, load)
  return (
    <section className="previous-versions" data-testid="previous-versions">
      <h3 className="section-title">{t(`${P}title`)}</h3>
      {failed && <p className="notice bad"><Icon name="warning" /><span>{t('inspector.loadFailed')}{' '}
        <button type="button" className="text-link" onClick={load}>{t('table.retry')}</button></span></p>}
      {versions && (
        <RecordList label={t(`${P}title`)} step={5}>
          {versions.map((v) => (
            <RecordRow key={v.id} data-version={v.id}
              title={<button type="button" className="text-link mono" aria-label={t(`${P}open`, { serial: serialHex(v.serial_number) })} onClick={() => onOpen?.(v.id)}><Breakable text={serialHex(v.serial_number)} /></button>}
              meta={`${t(`${P}replaced`, { date: formatDate(v.replaced_at) })} · ${previousVersionState(v, t)}`}
              action={keep && revocationPlanned(v) && <RowAction onClick={() => keep(v)}>{t(`${P}keep`)}</RowAction>} />
          ))}
        </RecordList>
      )}
    </section>
  )
}
