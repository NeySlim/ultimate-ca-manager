/** Says why a request failed, a refusal of the CA/Browser Forum mode with each of its violations (#483). */
import { createElement } from 'react'
import { CabfRefusal } from '../components/cabf/CabfRefusal'
import { cabfRefusalOf } from './cabf'

/** The violations of *refusal* in a dialog that only closes. */
export function showCabfRefusal(refusal, { showConfirm }, t) {
  return showConfirm(createElement(CabfRefusal, { refusal, t, className: 'notice bad cabf-refusal-dialog' }), {
    title: t('cabf.refused.title'), cancelText: null, confirmText: t('common.close'),
  })
}

/**
 * A refusal of the mode in a dialog listing its violations, anything else as the one-line error
 * (its message, else *fallback*). True when it was a refusal of the mode.
 */
export function reportFailure(error, fallback, notify, t) {
  const refusal = cabfRefusalOf(error)
  if (refusal && notify.showConfirm) {
    showCabfRefusal(refusal, notify, t)
    return true
  }
  notify.showError(error?.message || fallback)
  return false
}
