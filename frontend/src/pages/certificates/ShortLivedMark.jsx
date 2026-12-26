/**
 * The « Short-lived » chip of a certificate valid 7 days or less (#477). Its title says from when it
 * reads « To renew » and, when it carries noRevAvail (RFC 9608), that no revocation is published for it.
 */
import { Icon } from '../../components/atelier'
import { isShortLived, renewalWindowStart } from '../../lib/shortLived'
import { formatDate } from '../../lib/utils'

/** What the chip stands for, in a sentence or two: the inspector writes it out. */
export function shortLivedRule(item, t) {
  const from = renewalWindowStart(item)
  return [
    from && t('certificates.shortLived.rule', { date: formatDate(from.toISOString(), { time: true }) }),
    item?.no_rev_avail === true && t('certificates.shortLived.noRevocation'),
  ].filter(Boolean).join(' ')
}

export function ShortLivedMark({ item, t }) {
  if (item?.no_rev_avail !== true && !isShortLived(item)) return null
  return (
    <span className="chip" data-mark="short" data-testid="short-lived-badge" title={shortLivedRule(item, t)}>
      <Icon name="clock" />{t('certificates.shortLived.mark')}
    </span>
  )
}
