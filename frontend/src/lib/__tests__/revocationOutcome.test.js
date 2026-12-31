import { describe, it, expect, vi } from 'vitest'
import { approvedLocalOnlyRevocationWarning, bulkUnpublishedWarnings, leftValidWarnings, localOnlyRevocationWarning, previousRevokedText, warnOfRevocation } from '../revocationOutcome'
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
    const data = { unpublished: [{ ...pending, ids: [1] }, { ...pending, cause: 'no_key', ids: [2] }, { ...pending, ids: [3, 4] }] }
    expect(bulkUnpublishedWarnings(data, say)).toEqual([`revocation.publication.bulk(3|${C}|${T})`,
      'revocation.publication.bulk(1|revocation.publication.cause.no_key|revocation.publication.todo.no_key)'])
  })

  it('reads a cause it does not know as a signature that failed', () => {
    expect(causeOf('later', say).cause).toBe('revocation.publication.cause.signing_error')
  })
})

describe('what a revocation takes and leaves valid', () => {
  const say = (key, opts) => (opts ? `${key}(${Object.values(opts).join('|')})` : key)
  const cert = (id) => ({ id, name: `c${id}`, serial_number: String(id) })

  it('names the previous versions, those it failed on with who takes them again', () => {
    expect(previousRevokedText({ previous_revoked: [cert(26)] }, say)).toBe('previousVersions.revokedToo(1A)')
    expect(previousRevokedText({ previous_revoked: [] }, say)).toBeNull()
    expect(leftValidWarnings({ previous_not_revoked: [{ ...cert(26), retried: true }, { ...cert(27), retried: false }] }, say)).toEqual([
      'previousVersions.notRevokedRetried(1A)', 'previousVersions.notRevoked(1B)'])
    expect(leftValidWarnings(undefined, say)).toEqual([])
    expect(leftValidWarnings({ previous_not_revoked: [], same_key_certificates: null }, say)).toEqual([])
  })

  it('names the previous versions no CRL carries yet', () => {
    const said = leftValidWarnings({ previous_unpublished: [cert(26)] }, say)
    expect(said).toHaveLength(1)
    expect(said[0]).toContain('previousVersions.revokedUnpublished')
    expect(leftValidWarnings({ previous_unpublished: [] }, say)).toEqual([])
  })

  it('names the certificates of a compromised key the reader may see, and says there are others', () => {
    const left = (certificates, others, success) => leftValidWarnings({ same_key_certificates: { certificates, others }, success }, say)
    expect(left([cert(1)], false)).toEqual(['revocation.sameKey(c1 (#1))'])
    expect(left([cert(1)], true)).toEqual(['revocation.sameKey(c1 (#1)) revocation.sameKeyMore'])
    expect(left([], true)).toEqual(['revocation.sameKeyOthers'])
    expect(left([1, 2, 3, 4, 5, 6, 7].map(cert), false)[0]).toContain('c5 (#5), bulk.andMore(2)')
    // A later batch of the selection revoked it
    expect(left([cert(1)], false, [1])).toEqual([])
  })

  it('makes one message of it all, which stays when something is left valid', () => {
    const told = (lines, data, said) => { const show = vi.fn(); warnOfRevocation(lines, data, say, show, said); return show.mock.calls }
    const left = { previous_revoked: [cert(26)], previous_not_revoked: [cert(27)] }
    expect(told(['not published', null], left)).toEqual([['previousVersions.notRevoked(1B)\nnot published', 0]])
    expect(told(['not published'], {})).toEqual([['not published']])
    expect(told([null], {})).toEqual([])
    // The server's own message names them already
    expect(told(['Not told to the CA. Not revoked: 27', previousRevokedText(left, say)], left, 'Not told to the CA. Not revoked: 27'))
      .toEqual([['Not told to the CA. Not revoked: 27', 0]])
  })
})
