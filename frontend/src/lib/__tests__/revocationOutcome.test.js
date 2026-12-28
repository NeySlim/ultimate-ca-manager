import { describe, it, expect } from 'vitest'
import { approvedLocalOnlyRevocationWarning, bulkUnpublishedWarnings, localOnlyRevocationWarning } from '../revocationOutcome'
import { causeOf, publicationNotice } from '../revocationPublication'

const t = (key) => key

describe('localOnlyRevocationWarning', () => {
  it('warns when only the related certificate was not told to its ACME CA', () => {
    const res = { message: 'Revoked. Related certificate #7: not told', meta: { acme_ca_revoked: true, related_acme_local_only: 7 } }
    expect(localOnlyRevocationWarning(res, t)).toBe(res.message)
  })

  it('stays silent when the CA was told', () => {
    expect(localOnlyRevocationWarning({ message: 'ok', meta: { acme_ca_revoked: true } }, t)).toBeNull()
  })
})

describe('a revocation no client learns of', () => {
  const say = (key, opts) => (opts ? `${key}(${Object.values(opts).join('|')})` : key)
  const pending = { status: 'pending', cause: 'ca_offline' }
  const C = 'revocation.publication.cause.ca_offline'
  const T = 'revocation.publication.todo.ca_offline'

  it('replaces the plain success, for one certificate and for an approval', () => {
    const line = `revocation.publication.revoked revocation.publication.pending(${C}) ${T}`
    expect(localOnlyRevocationWarning({ message: 'Certificate revoked successfully', data: { revocation_publication: pending } }, say)).toBe(line)
    expect(approvedLocalOnlyRevocationWarning({ revoked: true, revocation_publication: pending }, say)).toBe(line)
  })

  it('says that OCSP already answers when only the CRL waits', () => {
    expect(publicationNotice({ status: 'partial', cause: 'hsm_unreachable' }, say).text)
      .toBe('revocation.publication.partial(revocation.publication.cause.hsm_unreachable)')
  })

  it('is silent once published, and on a revocation UCM keeps for itself', () => {
    for (const status of ['published', 'local']) {
      expect(localOnlyRevocationWarning({ data: { revocation_publication: { status, cause: null } } }, say)).toBeNull()
    }
    expect(publicationNotice(null, say)).toBeNull()
  })

  it('counts a selection by authority and cause', () => {
    const data = { success: [1, 2, 3], unpublished: [{ ...pending, ids: [1, 2] }, { status: 'local', cause: 'x', ids: [3] }] }
    expect(bulkUnpublishedWarnings(data, say)).toEqual([`revocation.publication.bulk(2|${C}|${T})`])
    expect(bulkUnpublishedWarnings({ success: [1] }, say)).toEqual([])
  })

  it('counts the certificates of every authority a cause stops: the line names none', () => {
    const data = { unpublished: [{ ...pending, ids: [1] }, { ...pending, cause: 'cdp_disabled', ids: [2] }, { ...pending, ids: [3, 4] }] }
    expect(bulkUnpublishedWarnings(data, say)).toEqual([`revocation.publication.bulk(3|${C}|${T})`,
      'revocation.publication.bulk(1|revocation.publication.cause.cdp_disabled|revocation.publication.todo.cdp_disabled)'])
  })

  it('reads a cause it does not know as a signature that failed', () => {
    expect(causeOf('later', say).cause).toBe('revocation.publication.cause.signing_error')
  })
})
