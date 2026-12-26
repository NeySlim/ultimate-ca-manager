// OpenSSL's example policy OID, assigned to no one
export const DEFAULT_POLICY_OID = '1.2.3.4.1'

/** What is wrong with the signer of the tokens: none dedicated is saved, so the CA signs, or nothing does in strict mode. */
export const signerWarning = (config, strict) => (config.signer?.configured ? null : strict ? 'tsa.strictNoSigner' : 'tsa.caSignerWarning')
