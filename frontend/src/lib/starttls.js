/**
 * The protocol a TLS probe speaks before the handshake (#496): `auto` reads the port (25 and 587
 * SMTP, 143 IMAP, 110 POP3, 389 LDAP, 21 FTP, any other direct TLS), the others are a manual choice.
 * The same list as the server's (backend/services/tls_starttls.py PROTOCOLS).
 */
export const PROTOCOLS = ['auto', 'tls', 'smtp', 'imap', 'pop3', 'ldap', 'ftp']

/** The ports `auto` reads as a STARTTLS service (server: tls_starttls.py AUTO_PORTS). */
export const AUTO_PORTS = { 25: 'smtp', 587: 'smtp', 143: 'imap', 110: 'pop3', 389: 'ldap', 21: 'ftp' }

/** The protocol `auto` uses on a port: its STARTTLS service, else direct TLS. */
export const autoProtocol = (port) => AUTO_PORTS[Number(port)] || 'tls'

/** The protocol a retry sends: auto when auto would choose the stored one, else the stored one. */
export const retryProtocol = (protocol, port) =>
  (!PROTOCOLS.includes(protocol) || protocol === autoProtocol(port) ? 'auto' : protocol)

const NAMES = { smtp: 'SMTP', imap: 'IMAP', pop3: 'POP3', ldap: 'LDAP', ftp: 'FTP' }

/** The words a protocol is shown with: a STARTTLS one by its name, direct TLS and auto translated. */
export function protocolLabel(protocol, t) {
  if (!protocol || protocol === 'auto') return t('common.protocolAuto')
  if (protocol === 'tls') return t('common.protocolTls')
  return NAMES[protocol] ? `${NAMES[protocol]} (STARTTLS)` : protocol
}

export const protocolOptions = (t) => PROTOCOLS.map((value) => ({ value, label: protocolLabel(value, t) }))
