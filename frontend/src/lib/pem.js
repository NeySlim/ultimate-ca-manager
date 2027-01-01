/** The DER bytes of a PEM block. */
export const pemToDer = (pem) => Uint8Array.from(atob(pem.replace(/-----[A-Z ]+-----|\s/g, '')), (c) => c.charCodeAt(0))

/** The first certificate of *pem*, without the chain that may follow it; '' without one. */
export const leafPem = (pem) => /-----BEGIN CERTIFICATE-----[\s\S]+?-----END CERTIFICATE-----\n?/.exec(pem || '')?.[0] || ''
