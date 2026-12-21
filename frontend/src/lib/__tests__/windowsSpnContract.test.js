/**
 * The browser half of the Windows SPN contract: the forest wizard composes its Kerberos principal from
 * the shared SPN as `_parse_spn` reads it, so the keytab its commands produce is one the upload accepts.
 * `backend/tests/test_windows_forest_wizard_contract.py` reads the same file.
 */
import { readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'

import { parseSpn } from '../../pages/settings/windowsForest'
import { ktpassCommands } from '../../pages/settings/windowsForestCommands'

const here = dirname(fileURLToPath(import.meta.url))
const contract = JSON.parse(readFileSync(join(here, '..', '..', '..', '..', 'contracts', 'windows_spn_contract.json'), 'utf8'))

describe('Windows SPN contract', () => {
  it('parseSpn follows the shared contract', () => {
    expect(contract.parse_spn.map((c) => c.spn)).toEqual(expect.arrayContaining(
      ['HTTP/ucm.example.com', 'HTTP/ucm.example.com@CORP.EXAMPLE', 'HTTP/UCM.Example.com', 'host/ucm.example.com', 'HTTP', '/x', 'HTTP/', '']))
    for (const { spn, parsed } of contract.parse_spn) {
      const got = parseSpn(spn)
      expect(got ? [got.service, got.host] : null, spn).toEqual(parsed)
    }
  })

  it('the ktpass command carries the principal of each contract row', () => {
    for (const { spn, realm, principal } of contract.principals) {
      const { service, host } = parseSpn(spn)
      const ktpass = ktpassCommands({ service, host, realm, account: 'svc-ucm' }).find((b) => b.id === 'ktpass')
      expect(ktpass.text.match(/\/princ (\S+)/)[1], spn).toBe(principal)
    }
  })
})
