/**
 * The browser half of `contracts/ssl_check_deadline.json` (#480): the page says how long a list of
 * hosts can take with the wait the server gives one silent host;
 * `backend/tests/test_ssl_check_deadline_contract.py` holds the server to the same number.
 */
import { readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'
import { SSL_CHECK_SECONDS } from '../sslTargets'

const here = dirname(fileURLToPath(import.meta.url))
const contract = JSON.parse(readFileSync(join(here, '..', '..', '..', '..', 'contracts', 'ssl_check_deadline.json'), 'utf8'))

describe('the wait on one host', () => {
  it('is the one the server gives', () => {
    expect(SSL_CHECK_SECONDS).toBe(contract.seconds_per_host)
  })
})
