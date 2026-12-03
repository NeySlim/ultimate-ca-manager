import { VALIDITY } from '../constants/config'

// Mirrors backend/services/xcep/policy_builder.py: the XCEP policy announces 20% of the validity.
export const xcepRenewalPeriodSeconds = (validityDays) =>
  Math.trunc((Number(validityDays) || VALIDITY.TEMPLATE_DEFAULT_DAYS) * 86400 * 0.2)

// Microsoft renews only with a renewal period above 8 hours; below it autoenrollment enrolls anew.
export const AUTOENROLL_MIN_RENEWAL_SECONDS = 8 * 3600

export const autoenrollRenewalTooShort = ({ autoenroll_enabled, validity_days }) => {
  const period = xcepRenewalPeriodSeconds(validity_days)
  return Boolean(autoenroll_enabled) && period > 0 && period <= AUTOENROLL_MIN_RENEWAL_SECONDS
}
