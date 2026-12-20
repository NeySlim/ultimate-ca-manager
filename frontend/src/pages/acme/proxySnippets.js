/**
 * Ready-to-copy client configuration for the ACME proxy: certbot and acme.sh as
 * docs/integrations/acme-proxy-clients.md writes them, Traefik with lego's `exec` provider and
 * its propagation checks off (`propagation.disableChecks`, Traefik v3.3; v3.2 and before:
 * `dnsChallenge.disablePropagationCheck`). Every client skips its own DNS step: UCM writes the TXT record.
 * With `eab`, UCM's own EAB is required: the options carry placeholders the operator fills.
 */

export const PROXY_SNIPPET_IDS = ['certbot', 'acmesh', 'traefik']

const EAB_KID = '<EAB_KID>'
const EAB_HMAC = '<EAB_HMAC>'

const ACMESH_DNSAPI = `#!/usr/bin/env sh
# No-op DNS API for the UCM ACME proxy. UCM creates the TXT record itself.

# Usage: dns_ucmproxy_add _acme-challenge.www.example.com "txt-value"
dns_ucmproxy_add() {
  return 0
}

# Usage: dns_ucmproxy_rm _acme-challenge.www.example.com "txt-value"
dns_ucmproxy_rm() {
  return 0
}
`

const lines = (...parts) => parts.filter((p) => p !== null).join('\n')

export function certbotCommand({ directoryUrl, domain = 'app.example.com', email = 'admin@example.com', eab = false }) {
  return lines(
    'certbot certonly \\',
    `  --server ${directoryUrl} \\`,
    '  --authenticator manual \\',
    '  --preferred-challenges dns-01 \\',
    '  --manual-auth-hook /bin/true \\',
    '  --manual-cleanup-hook /bin/true \\',
    `  --non-interactive --agree-tos -m ${email} \\`,
    eab ? `  --eab-kid ${EAB_KID} --eab-hmac-key ${EAB_HMAC} \\` : null,
    `  -d ${domain}`,
  )
}

function acmeShCommand({ directoryUrl, domain, eab }) {
  return lines(
    'acme.sh --issue \\',
    `  --server ${directoryUrl} \\`,
    '  --dns dns_ucmproxy \\',
    '  --dnssleep 30 \\',
    eab ? `  --eab-kid ${EAB_KID} --eab-hmac-key ${EAB_HMAC} \\` : null,
    `  -d ${domain}`,
  )
}

function traefikConfig({ directoryUrl, domain, email, eab }) {
  return lines(
    '# Traefik v3.3 or later (before v3.3: dnsChallenge.disablePropagationCheck: true)',
    '# Environment of the Traefik process: EXEC_PATH=/bin/true',
    'certificatesResolvers:',
    '  ucm-proxy:',
    '    acme:',
    `      email: ${email}`,
    '      storage: /data/ucm-proxy-acme.json',
    `      caServer: "${directoryUrl}"`,
    eab ? `      eab:\n        kid: "${EAB_KID}"\n        hmacEncoded: "${EAB_HMAC}"` : null,
    '      dnsChallenge:',
    '        provider: exec',
    '        propagation:',
    '          disableChecks: true',
    `# On a router: tls.certResolver=ucm-proxy, tls.domains[0].main=${domain}`,
    '',
  )
}

/** The three clients' configuration for one proxy directory and one domain: [{ id, parts: [{ id, path?, code }] }]. */
export function buildProxySnippets({ directoryUrl, domain = 'app.example.com', email = 'admin@example.com', eab = false }) {
  const args = { directoryUrl, domain: domain || 'app.example.com', email: String(email || '').trim() || 'admin@example.com', eab }
  return [
    { id: 'certbot', parts: [{ id: 'command', code: certbotCommand(args) }] },
    { id: 'acmesh', parts: [{ id: 'file', path: '~/.acme.sh/dnsapi/dns_ucmproxy.sh', code: ACMESH_DNSAPI }, { id: 'command', code: acmeShCommand(args) }] },
    { id: 'traefik', parts: [{ id: 'config', code: traefikConfig(args) }] },
  ]
}
