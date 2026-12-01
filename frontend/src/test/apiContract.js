/**
 * A real API answer from contracts/api/<name>.json, a fresh copy for each call: a backend test checks
 * the server still answers this shape (backend/tests/api_contract.py), so a mock built on it cannot
 * invent a field or give one another type.
 */
import { readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

const root = join(dirname(fileURLToPath(import.meta.url)), '..', '..', '..', 'contracts', 'api')

export function apiContract(name) {
  return JSON.parse(readFileSync(join(root, `${name}.json`), 'utf8')).response
}
