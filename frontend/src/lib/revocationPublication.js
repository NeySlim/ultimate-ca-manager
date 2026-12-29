/**
 * Where a revocation stands for the clients, as the server answers it (revocation_publication): null when
 * there is nothing to say (published, or no answer), else what is missing and what to do, in the
 * interface's language. status: partial (OCSP answers, the CRL does not), pending, local.
 */
const CAUSES = ['ca_offline', 'no_key', 'awaiting_certificate', 'hsm_unreachable', 'key_unreadable', 'key_mismatch',
  'refused', 'crl_unreadable', 'signing_error', 'not_signed_yet', 'not_served']

/** Why the CRL of an authority is not signed, and what to do; an unknown code reads as a failure to sign. */
export function causeOf(code, t) {
  const cause = CAUSES.includes(code) ? code : 'signing_error'
  return { cause: t(`revocation.publication.cause.${cause}`), todo: t(`revocation.publication.todo.${cause}`) }
}

export function publicationNotice(publication, t) {
  if (!publication || !['partial', 'pending'].includes(publication.status)) return null
  const { cause, todo } = causeOf(publication.cause, t)
  return { status: publication.status, text: t(`revocation.publication.${publication.status}`, { cause }), todo }
}

/** The notice in one line, after « revoked in UCM »: what a toast says instead of a plain success. */
export function publicationWarning(publication, t) {
  const notice = publicationNotice(publication, t)
  return notice && [t('revocation.publication.revoked'), notice.text, notice.todo].join(' ')
}
