/**
 * The other certificates of a CA's key, in the dialog that revokes it: ticked by default for a compromise,
 * those only their own issuer can revoke named with where to go.
 */
import { useTranslation } from 'react-i18next'
import { Icon } from '../atelier/Icon'
import { formatDate } from '../../lib/utils'
import { serialHex } from '../../lib/certificateDetail'
import { commonNameOf } from '../../lib/crossCertificates'

/** One certificate: what it is and who issued it, its end and number unless brief, and where it is revoked when not here. */
export function KeyCertificateLine({ entry, brief = false }) {
  const { t } = useTranslation()
  const issuer = entry.issuer_ca_name || commonNameOf(entry.issuer)
  return (
    <span>
      {t(`cas.keyCerts.kind.${entry.kind}`, { issuer })}
      {!brief && (
        <small className="muted" style={{ display: 'block', overflowWrap: 'anywhere' }}>
          {t('cas.keyCerts.until', { date: formatDate(entry.valid_to, { time: false }), serial: serialHex(entry.serial_number) })}
        </small>
      )}
      {entry.action !== 'revoke' && (
        <small style={{ display: 'block' }}><strong>{t(`cas.keyCerts.action.${entry.action}`, { issuer })}</strong></small>
      )}
      {!brief && entry.issuer_offline && <small className="muted" style={{ display: 'block' }}>{t('cas.keyCerts.issuerOffline', { issuer })}</small>}
    </span>
  )
}

export function KeyCertificatesChoice({ choice }) {
  const { t } = useTranslation()
  const { entries, selected, toggle } = choice
  if (entries === 'unknown') {
    return <p className="notice warn" style={{ marginTop: 18 }} data-testid="key-certificates-unknown"><Icon name="warning" /><span>{t('cas.keyCerts.unknown')}</span></p>
  }
  if (!entries?.length) return null
  return (
    <fieldset style={{ marginTop: 18 }} data-testid="key-certificates">
      <legend>{t('cas.keyCerts.title')}</legend>
      <p className="small muted">{t('cas.keyCerts.hint')}</p>
      {entries.map((entry) => (entry.action === 'revoke' ? (
        <label key={entry.fingerprint_sha256} className="checkbox-line" style={{ marginTop: 8 }}>
          <input type="checkbox" checked={selected.includes(entry.fingerprint_sha256)} onChange={() => toggle(entry.fingerprint_sha256)} />
          <KeyCertificateLine entry={entry} />
        </label>
      ) : (
        <div key={entry.fingerprint_sha256} className="checkbox-line" style={{ marginTop: 8, cursor: 'default' }} data-action={entry.action}>
          <Icon name="warning" /><KeyCertificateLine entry={entry} />
        </div>
      )))}
    </fieldset>
  )
}
