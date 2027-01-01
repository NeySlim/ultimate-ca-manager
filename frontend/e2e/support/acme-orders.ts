import { execFileSync } from 'node:child_process'

// An ACME client order needs a live external CA to exist: a managed run (scripts/ci/e2e.sh) writes
// the row straight into the instance's SQLite file instead (UCM_E2E_DB), with the instance's Python.
const PYTHON = process.env.UCM_E2E_PYTHON || 'python3'
export const CAN_SEED_ORDERS = !!process.env.UCM_E2E_DB

const INSERT = `
import json, sqlite3, sys
from datetime import datetime
path, domain, status, provider, held = *sys.argv[1:5], json.loads(sys.argv[5])
db = sqlite3.connect(path, timeout=30)
cur = db.execute(
    "INSERT INTO acme_client_orders (domains, challenge_type, environment, key_source, status, renewal_enabled,"
    " dns_provider_id, created_at, certificate_id, sent_csr) VALUES (?, 'dns-01', 'production', 'generate', ?, 1, ?, ?, ?, ?)",
    (json.dumps([domain]), status, int(provider) if provider else None, datetime.utcnow().isoformat(sep=' '),
     held.get('certificateId'), held.get('csrPem')))
db.commit()
print(cur.lastrowid)
`

/** A DNS-01 order in `status` (issued by default) for `domain`, on the DNS provider `providerId` (none: manual DNS),
 * with the certificate and the CSR sent it holds; its id. */
export function seedOrder(domain: string, providerId: number | null, status = 'issued', held: { certificateId?: number, csrPem?: string } = {}): number {
  const out = execFileSync(PYTHON, ['-I', '-c', INSERT, process.env.UCM_E2E_DB!, domain, status, providerId ? String(providerId) : '', JSON.stringify(held)], { encoding: 'utf8' })
  return Number(out.trim())
}
