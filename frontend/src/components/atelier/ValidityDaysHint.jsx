/**
 * The reminder under a validity field counted in days (#477): the duration in the interface's
 * compound form (« ≈ 1 y 4 mo ») and the end it would have if the certificate were issued now.
 */
import { useTranslation } from 'react-i18next'
import { validityDaysText } from '../../lib/relativeTime'

/** `t` overrides the hook's for a form that is handed its own (the issue form). */
export function ValidityDaysHint({ days, id, now, t: given }) {
  const { t: own } = useTranslation()
  const text = validityDaysText(days, given || own, now === undefined ? undefined : { now })
  if (!text) return null
  return <small id={id} className="validity-hint" data-testid="validity-hint">{text}</small>
}

export default ValidityDaysHint
