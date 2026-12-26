/**
 * The « Short-lived » chip of a certificate valid 7 days or less (#477). Its title says from when it
 * reads « To renew » and, when it carries noRevAvail (RFC 9608), that no revocation is published for it.
 */
import { Icon } from '../../components/atelier'
import { isShortLived, shortLivedRule } from '../../lib/shortLived'

export function ShortLivedMark({ item, t }) {
  if (item?.no_rev_avail !== true && !isShortLived(item)) return null
  return (
    <span className="chip" data-mark="short" data-testid="short-lived-badge" title={shortLivedRule(item, t)}>
      <Icon name="clock" /><span className="mark-words">{t('certificates.shortLived.mark')}</span>
    </span>
  )
}
