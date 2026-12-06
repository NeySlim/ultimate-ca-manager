/**
 * The reminder under a validity that stays in whole days (#477, D8: authorities, cross and serial
 * reissues, the TSA signer): the DurationField's own reminder, read in days.
 */
import { DurationHint } from './DurationField'
import { daysDuration } from '../../lib/duration'

/** `t` overrides the hook's for a form that is handed its own. */
export function ValidityDaysHint({ days, id, now, t }) {
  return <DurationHint id={id} value={daysDuration(days)} now={now} t={t} />
}

export default ValidityDaysHint
