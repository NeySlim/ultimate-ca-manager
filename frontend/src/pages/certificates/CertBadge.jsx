/** The mockup's badge() of a certificate and its expiry cell (tableView()). */
import { Pill } from '../../components/atelier'
import { formatDate } from '../../lib/utils'
import { serverMs } from '../../lib/serverTime'
import { relativeShort } from '../../lib/relativeTime'
import { isNoExpiry } from '../../lib/expiry'
import { STATES, stateOf } from './certState'
import { isShortLived } from '../../lib/shortLived'
import { ChainRevokedMark } from './ChainRevokedMark'
import { chainRevocation } from '../../lib/certificateDetail'

/** The state badge of a certificate (unknown states read « Inconnu »), then the mark of a revoked chain (#479). */
export function CertBadge({ cert, t }) {
  const state = stateOf(cert)
  const s = STATES[state]
  const pill = s ? <Pill label={t(s.key)} tone={s.tone} icon={s.icon} /> : <Pill label={t('common.unknown')} tone="muted" icon="help" />
  // A revoked certificate says enough by itself
  if (state === 'revoked' || !chainRevocation(cert)) return pill
  return <span className="cert-state">{pill}<ChainRevokedMark cert={cert} t={t} /></span>
}

/** The expiry cell: the date (and its hour for a short-lived certificate), then what is left (« 5 h 12 min », « 3 j », « 1 a 4 mois », « Échu », « Révoqué »). */
export function ExpiryCell({ row, t }) {
  if (!row.valid_to) return <span className="expiry-cell">—</span>
  const state = stateOf(row)
  // 9999-12-31T23:59:59Z (#497): no date and nothing left to count
  if (isNoExpiry(row.valid_to)) {
    return <span className="expiry-cell">{t('common.noExpiry')}{state === 'revoked' && <span className="remaining muted">{t('common.revoked')}</span>}</span>
  }
  const lapsed = serverMs(row.valid_to) <= Date.now()
  const left = state === 'revoked' ? t('common.revoked') : relativeShort(row.valid_to, t)
  return (
    <span className={state === 'expiring' ? 'expiry-cell warn' : 'expiry-cell'}>
      {formatDate(row.valid_to, { time: isShortLived(row) })}
      <span className={lapsed && state !== 'revoked' ? 'remaining bad' : 'remaining muted'}>{left}</span>
    </span>
  )
}

