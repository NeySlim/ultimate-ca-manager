/**
 * The client configuration of the proxy setup's last step, byte for byte: certbot and acme.sh as
 * docs/integrations/acme-proxy-clients.md writes them, Traefik as the wiki's « Client configuration notes ».
 */
import { describe, it, expect } from 'vitest'
import { buildProxySnippets, PROXY_SNIPPET_IDS } from '../proxySnippets'

const URL = 'https://ucm.example.com:8443/acme/proxy/zerossl/directory'
const byId = (snippets, id) => snippets.find((s) => s.id === id)

describe('proxySnippets', () => {
  it('gives certbot, acme.sh and Traefik, in that order', () => {
    expect(PROXY_SNIPPET_IDS).toEqual(['certbot', 'acmesh', 'traefik'])
    expect(buildProxySnippets({ directoryUrl: URL, domain: 'app.example.com' }).map((s) => s.id)).toEqual(PROXY_SNIPPET_IDS)
  })

  it('writes certbot with the URL and the domain', () => {
    const certbot = byId(buildProxySnippets({ directoryUrl: URL, domain: 'app.example.com' }), 'certbot')
    expect(certbot.parts).toEqual([{ id: 'command', code: `certbot certonly \\
  --server https://ucm.example.com:8443/acme/proxy/zerossl/directory \\
  --authenticator manual \\
  --preferred-challenges dns-01 \\
  --manual-auth-hook /bin/true \\
  --manual-cleanup-hook /bin/true \\
  --non-interactive --agree-tos -m admin@example.com \\
  -d app.example.com` }])
  })

  it('writes the acme.sh DNS API file and the command with --dnssleep', () => {
    const acmesh = byId(buildProxySnippets({ directoryUrl: URL, domain: 'app.example.com' }), 'acmesh')
    expect(acmesh.parts).toEqual([
      { id: 'file', path: '~/.acme.sh/dnsapi/dns_ucmproxy.sh', code: `#!/usr/bin/env sh
# No-op DNS API for the UCM ACME proxy. UCM creates the TXT record itself.

# Usage: dns_ucmproxy_add _acme-challenge.www.example.com "txt-value"
dns_ucmproxy_add() {
  return 0
}

# Usage: dns_ucmproxy_rm _acme-challenge.www.example.com "txt-value"
dns_ucmproxy_rm() {
  return 0
}
` },
      { id: 'command', code: `acme.sh --issue \\
  --server https://ucm.example.com:8443/acme/proxy/zerossl/directory \\
  --dns dns_ucmproxy \\
  --dnssleep 30 \\
  -d app.example.com` },
    ])
  })

  it('writes Traefik with the exec provider, its checks off and the version that names them', () => {
    const traefik = byId(buildProxySnippets({ directoryUrl: URL, domain: 'app.example.com' }), 'traefik')
    expect(traefik.parts).toEqual([{ id: 'config', code: `# Traefik v3.3 or later (before v3.3: dnsChallenge.disablePropagationCheck: true)
# Environment of the Traefik process: EXEC_PATH=/bin/true
certificatesResolvers:
  ucm-proxy:
    acme:
      email: admin@example.com
      storage: /data/ucm-proxy-acme.json
      caServer: "https://ucm.example.com:8443/acme/proxy/zerossl/directory"
      dnsChallenge:
        provider: exec
        propagation:
          disableChecks: true
# On a router: tls.certResolver=ucm-proxy, tls.domains[0].main=app.example.com
` }])
  })

  it('adds the EAB options of UCM as placeholders when UCM requires them', () => {
    const snippets = buildProxySnippets({ directoryUrl: URL, domain: 'app.example.com', eab: true })
    expect(byId(snippets, 'certbot').parts[0].code).toContain('  --non-interactive --agree-tos -m admin@example.com \\\n  --eab-kid <EAB_KID> --eab-hmac-key <EAB_HMAC> \\\n  -d app.example.com')
    expect(byId(snippets, 'acmesh').parts[1].code).toContain('  --dnssleep 30 \\\n  --eab-kid <EAB_KID> --eab-hmac-key <EAB_HMAC> \\\n  -d app.example.com')
    expect(byId(snippets, 'traefik').parts[0].code).toContain('      caServer: "https://ucm.example.com:8443/acme/proxy/zerossl/directory"\n      eab:\n        kid: "<EAB_KID>"\n        hmacEncoded: "<EAB_HMAC>"\n      dnsChallenge:')
    for (const s of buildProxySnippets({ directoryUrl: URL, domain: 'app.example.com' })) {
      for (const p of s.parts) expect(p.code).not.toContain('EAB')
    }
  })

  it('writes the contact e-mail given, the placeholder when none is', () => {
    const mine = buildProxySnippets({ directoryUrl: URL, domain: 'app.example.com', email: 'pki@corp.example.org' })
    expect(byId(mine, 'certbot').parts[0].code).toContain('--agree-tos -m pki@corp.example.org \\')
    expect(byId(mine, 'traefik').parts[0].code).toContain('      email: pki@corp.example.org\n')
    for (const email of ['', '  ', null]) {
      expect(byId(buildProxySnippets({ directoryUrl: URL, email }), 'certbot').parts[0].code).toContain('-m admin@example.com \\')
    }
  })

  it('puts a placeholder where no domain is known yet', () => {
    expect(byId(buildProxySnippets({ directoryUrl: URL }), 'certbot').parts[0].code).toContain('-d app.example.com')
  })
})
