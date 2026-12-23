import { execFileSync } from 'node:child_process'
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'

// pki.py runs with the instance's Python (scripts/ci/e2e.sh), which has cryptography and asn1crypto
const PYTHON = process.env.UCM_E2E_PYTHON || 'python3'
const SCRIPT = fileURLToPath(new URL('./pki.py', import.meta.url))

function pki(...args: string[]) {
  return JSON.parse(execFileSync(PYTHON, [SCRIPT, ...args], { encoding: 'utf8' }))
}

/** A leaf certificate of a root UCM does not hold: its PEM, its key, and its PKCS#12 under `password`. */
export function externalLeaf(cn: string, password: string): { certPem: string, keyPem: string, p12: Buffer, serial: string } {
  const r = pki('leaf', cn, password)
  return { certPem: r.cert_pem, keyPem: r.key_pem, p12: Buffer.from(r.p12, 'base64'), serial: r.serial_number }
}

/** A P-521 root signed with ecdsa-with-SHA512, without SKI nor AKI, and its SEC1 key (PEM). */
export function p521Root(cn: string): { certPem: string, keyPem: string } {
  const r = pki('p521root', cn)
  return { certPem: r.cert_pem, keyPem: r.key_pem }
}

/** `cn` under an intermediate and a root made outside UCM: the three PEMs. */
export function fullchain(cn: string): { leafPem: string, interPem: string, rootPem: string } {
  const r = pki('fullchain', cn)
  return { leafPem: r.leaf_pem, interPem: r.inter_pem, rootPem: r.root_pem }
}

/** An EC P-256 CSR naming `cn` in its subject and as its DNS name (DER). */
export function csrDer(cn: string): Buffer {
  return Buffer.from(pki('csr', cn).csr_der, 'base64')
}

/** A SCEP PKCSReq of a new RSA key for `cn`, enveloped for the CA of `caPem`; its CSR carries `challenge` when given. */
export function scepRequest(caPem: string, cn: string, challenge?: string): { message: Buffer, transactionId: string } {
  const dir = mkdtempSync(join(tmpdir(), 'ucm-e2e-scep-'))
  try {
    writeFileSync(join(dir, 'ca.pem'), caPem)
    const r = pki('scep', join(dir, 'ca.pem'), cn, ...(challenge ? [challenge] : []))
    return { message: Buffer.from(r.message, 'base64'), transactionId: r.transaction_id }
  } finally {
    rmSync(dir, { recursive: true, force: true })
  }
}
