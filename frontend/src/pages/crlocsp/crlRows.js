/** An authority as the CRL / OCSP page shows it: with its CRL, its state in words. */
export const STATE_ORDER = ['current', 'soon', 'incomplete', 'expired', 'none']

/**
 * The number of a CRL (or `base_crl_number`) as sent in text: past 2^53 the browser rounds the JSON number.
 * A null text is a CRL that carries no number; a node not upgraded yet sends no text at all.
 */
export const crlNumberOf = (crl, field = 'crl_number') => (crl?.[`${field}_text`] === undefined ? crl?.[field] : crl[`${field}_text`])
/** Its number in words, '—' for a CRL that carries none. */
export const crlNumberText = (t, ca) => (ca.crl_number == null ? '—' : t('crlOcsp.numberOf', { number: ca.crl_number }))

/** Each authority with the CRL it published, if any. */
export const crlRows = (cas, crls) => cas.map((ca) => {
  const crl = crls.find((c) => c.ca_id === ca.id || c.caref === ca.refid)
  return {
    ...ca, has_crl: !!crl, crl_number: crlNumberOf(crl), revoked_count: crl?.revoked_count || 0, crl_updated: crl?.this_update || crl?.updated_at,
    crl_next_update: crl?.next_update, crl_next_publish: crl?.next_publish, delta_crl: crl?.delta_crl || null,
    unlisted_revocations: crl?.unlisted_revocations || 0, signing_block: crl?.signing_block || null,
  }
})
export const nameOf = (ca) => ca.descr || ca.name || ca.common_name
/** UCM can sign for it: an authority held without its key only shows what was published elsewhere. */
export const withKey = (ca) => ca.has_private_key !== false
export const ocspText = (t, ca) => t(ca.ocsp_enabled ? 'crlOcsp.ocspActive' : 'crlOcsp.ocspInactive')
/** The responder as a state of service, for a row of facts. */
export const ocspState = (t, ca) => [ca.ocsp_enabled ? 'good' : 'muted', ocspText(t, ca), ca.ocsp_enabled ? 'check' : 'none']
