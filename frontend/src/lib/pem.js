/** The DER bytes of a PEM block. */
export const pemToDer = (pem) => Uint8Array.from(atob(pem.replace(/-----[A-Z ]+-----|\s/g, '')), (c) => c.charCodeAt(0))

/** The first certificate of *pem*, without the chain that may follow it; '' without one. */
export const leafPem = (pem) => /-----BEGIN CERTIFICATE-----[\s\S]+?-----END CERTIFICATE-----\n?/.exec(pem || '')?.[0] || ''

const PRIVATE_KEY = /^-----BEGIN ((?:[A-Z]+ )?PRIVATE KEY)-----\r?\n(?:[A-Za-z-]+: .*\r?\n)*(?:\r?\n)?(?:[A-Za-z0-9+/=]+\r?\n)+-----END \1-----(?:\r?\n)?/m

/** The private key of *text*, one whole PEM block, without what may stand around it; '' without one. */
export const privateKeyPem = (text) => (typeof text === 'string' && PRIVATE_KEY.exec(text)?.[0]) || ''
