/**
 * The « No revocation » chip of a short-lived certificate that carries noRevAvail (RFC 9608, #477):
 * no CRL entry nor OCSP pointer is ever published for it. A server without the field shows none.
 */
import { Icon } from '../../components/atelier'

export function NoRevocationMark({ item, t }) {
  if (item?.no_rev_avail !== true) return null
  return (
    <span className="chip" data-mark="norev" data-testid="no-revocation-badge" title={t('certificates.noRevocationHint')}>
      <Icon name="clock" />{t('certificates.noRevocation')}
    </span>
  )
}

export default NoRevocationMark
