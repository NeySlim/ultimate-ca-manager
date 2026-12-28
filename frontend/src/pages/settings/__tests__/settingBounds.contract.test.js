/**
 * The browser half of `contracts/setting_bounds.json`: what the settings pages let through is what
 * the server accepts; `backend/tests/test_setting_bounds_contract.py` holds the server to it.
 */
import { readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'
import { fieldProblems } from '../fieldChecks'
import { BOUNDS } from '../../acme/client/useClientSettingsForm'

const here = dirname(fileURLToPath(import.meta.url))
const { settings } = JSON.parse(readFileSync(join(here, '..', '..', '..', '..', '..', 'contracts', 'setting_bounds.json'), 'utf8'))
const CLIENT = 'acme.client.'
// The unit a field is typed in, in the unit stored
const STEP = { session_timeout: 60, lockout_duration: 60, session_max_lifetime: 3600 }
const PARTS = {
  syslog_port: ['syslog.port', (v) => ({ settings: {}, syslog: { enabled: true, host: 'a.example', port: v } })],
  auto_renewal_days: ['ar.days_before_expiry', (v) => ({ settings: {}, ar: { days_before_expiry: v } })],
}

const accepted = (key, value) => {
  const [field, draft] = PARTS[key] || [key, (v) => ({ settings: { [key]: v } })]
  return !(field in fieldProblems(draft(value), [field]))
}

describe('the bounds of the numeric settings', () => {
  const pages = Object.entries(settings).filter(([key]) => !key.startsWith(CLIENT))
  it.each(pages)('%s is checked as the server does', (key, { min, max, zero }) => {
    const step = STEP[key] || 1
    expect(accepted(key, min)).toBe(true)
    // No max: the page leaves the server's own ceiling to its answer
    if (max !== undefined) expect([max, max + step].map((v) => accepted(key, v))).toEqual([true, false])
    expect(accepted(key, -step)).toBe(false)
    if (min > 0) expect(accepted(key, min - step)).toBe(min - step === 0 && zero === true)
    if (zero) expect(accepted(key, 0)).toBe(true)
  })

  it('the ACME client settings use the same', () => {
    const client = Object.entries(settings).filter(([key]) => key.startsWith(CLIENT))
    expect(BOUNDS).toEqual(Object.fromEntries(client.map(([key, { min, max }]) => [key.slice(CLIENT.length), [min, max]])))
  })
})
