/** What a real instance answered (answers.json, copied as is; only the secret of the key is cut): no value is written by hand. */
import answers from './answers.json'

export { answers }
export const signingCertificate = (extra = {}) => ({ ...answers.signingCertificate, ...extra })
export const webCertificate = (extra = {}) => ({ ...answers.webCertificate, ...extra })
export const profile = (extra = {}) => ({ ...answers.profile, ...extra })
export const key = (extra = {}) => ({ ...answers.profile.keys[0], ...extra })
export const signature = (extra = {}) => ({ ...answers.signature, ...extra })
/** A line as it is opened, before its signature. */
export const unfinished = (extra = {}) => signature({ state: 'pending', completed_at: null, timestamp_serial: null, timestamp_time: null, ...extra })

/** What names the key of the samples for good. */
export const REFERENCE = key().key_reference
export const REFID = answers.signingCertificate.refid
export const THUMBPRINT = answers.signingCertificate.thumbprint_sha256
