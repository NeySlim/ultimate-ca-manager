import { durationBody, durationSeconds } from '../../lib/duration'

/** The validity typed in the field as the server takes it (#477): days or seconds; empty or unreadable is the default year. */
export const validityBody = (value) => (durationSeconds(value) > 0 ? durationBody(value) : { validity_days: 365 })
