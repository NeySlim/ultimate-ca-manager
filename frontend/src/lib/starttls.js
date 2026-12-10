/**
 * The protocol a TLS probe speaks before the handshake (#496): `auto` reads the port (25 and 587
 * SMTP, 143 IMAP, 110 POP3, 389 LDAP, 21 FTP, any other direct TLS), the others are a manual choice.
 * The same list as the server's (backend/services/tls_starttls.py PROTOCOLS).
 */
export const PROTOCOLS = ['auto', 'tls', 'smtp', 'imap', 'pop3', 'ldap', 'ftp']

const NAMES = { smtp: 'SMTP', imap: 'IMAP', pop3: 'POP3', ldap: 'LDAP', ftp: 'FTP' }

/** The words a protocol is shown with: a STARTTLS one by its name, direct TLS and auto translated. */
export function protocolLabel(protocol, t) {
  if (!protocol || protocol === 'auto') return t('common.protocolAuto')
  if (protocol === 'tls') return t('common.protocolTls')
  return NAMES[protocol] ? `${NAMES[protocol]} (STARTTLS)` : protocol
}

export const protocolOptions = (t) => PROTOCOLS.map((value) => ({ value, label: protocolLabel(value, t) }))
