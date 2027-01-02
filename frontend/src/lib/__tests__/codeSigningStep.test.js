/** The step of a CI, run by sh as it is shown: only osslsigncode, curl and base64 are stand-ins, with the behaviours that matter. */
import { spawnSync } from 'node:child_process'
import { chmodSync, existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { ciStep } from '../codeSigning'

// Like 2.17: overwrites no file, refuses an empty signature; fails to read the file when told
const OSSLSIGNCODE = `#!/bin/sh
verb=$1; shift
while [ $# -gt 0 ]; do case $1 in -in) in=$2;; -out) out=$2;; -sigin) sig=$2;; esac; shift 2; done
[ ! -e "$out" ] || { echo "Overwriting an existing file is not supported." >&2; exit 255; }
if [ "$verb$UNREADABLE" = extract-data1 ]; then echo "Unrecognized file type" >&2; exit 255; fi
if [ "$verb" = extract-data ]; then cat "$in" > "$out"; else [ -s "$sig" ] || { echo "file is too short: $sig" >&2; exit 255; }; cat "$in" "$sig" > "$out"; fi
`
// Signs by echoing what was asked, or gives the refusal it was told: with -f, exit 22 and no body
const CURL = `#!/bin/sh
: > curl-called
for a in "$@"; do case $a in --fail) fail=1;; --*) ;; -*f*) fail=1;; esac; done
if [ -n "$REFUSAL" ]; then cat > /dev/null; [ -z "$fail" ] || { echo 'curl: (22) The requested URL returned error' >&2; exit 22; }; printf '%s' "$REFUSAL"; else jq '{data: {signature: ("for " + .profile + ":" + (.request | @base64d) | @base64)}}'; fi
`
// The options each system takes; an old macOS reads -d as "debug", and encodes
const BASE64 = `#!${process.execPath}
const [option, ...more] = process.argv.slice(2)
const decode = { gnu: ['-d', '--decode'], busybox: ['-d'], oldMac: ['-D', '--decode'] }[process.env.SYSTEM]
const encode = { gnu: [undefined, '-w0'], busybox: [undefined, '-w0'], oldMac: [undefined, '-d'] }[process.env.SYSTEM]
if (more.length || ![...decode, ...encode].includes(option)) { console.error('base64: invalid option'); process.exit(1) }
const input = require('node:fs').readFileSync(0)
if (decode.includes(option)) process.stdout.write(Buffer.from(input.toString(), 'base64'))
else process.stdout.write(process.env.SYSTEM === 'oldMac' || option === '-w0' ? input.toString('base64') : input.toString('base64').replace(/.{76}/g, '$&\\n') + '\\n')
`
const MODES = [['sh'], ['bash', '-eo', 'pipefail']]
const hasJq = spawnSync('jq', ['--version']).status === 0
let dir
beforeEach(() => {
  dir = mkdtempSync(join(tmpdir(), 'ci-step-'))
  mkdirSync(join(dir, 'bin'))
  for (const [name, text] of [['osslsigncode', OSSLSIGNCODE], ['curl', CURL], ['base64', BASE64]]) { writeFileSync(join(dir, 'bin', name), text); chmodSync(join(dir, 'bin', name), 0o755) }
})
afterEach(() => rmSync(dir, { recursive: true, force: true }))

const run = ([shell, ...options], content, env = {}) => {
  writeFileSync(join(dir, 'setup.exe'), content)
  return spawnSync(shell, [...options, '-c', ciStep({ origin: 'https://ucm.example.com', profile: `Bob's "x"` })], {
    cwd: dir, encoding: 'utf8', env: { PATH: `${join(dir, 'bin')}:${process.env.PATH}`, UCM_KEY: 'k', SYSTEM: 'gnu', ...env } })
}
const signed = () => readFileSync(join(dir, 'setup-signed.exe'), 'utf8')

describe.skipIf(!hasJq).each(MODES)('the step of a CI under %s %s %s', (...mode) => {
  const shell = mode.filter(Boolean)

  it('signs, and signs the new file when it runs again in the same folder', () => {
    expect(run(shell, 'first').status).toBe(0)
    expect(signed()).toBe(`firstfor Bob's "x":first`)
    expect(run(shell, 'second').status).toBe(0)
    expect(signed()).toBe(`secondfor Bob's "x":second`)
  })

  it.each(['gnu', 'busybox', 'oldMac'])('encodes and decodes with the base64 of %s', (SYSTEM) => {
    const long = 'x'.repeat(200)
    expect(run(shell, long, { SYSTEM }).status).toBe(0)
    expect(signed()).toBe(`${long}for Bob's "x":${long}`)
  })

  it('a refusal stops it with the words of UCM, and leaves no signed file, not even an earlier one', () => {
    run(shell, 'first')
    const { status, stderr } = run(shell, 'second', { REFUSAL: JSON.stringify({ error: true, status: 429, message: 'The profile signs at most 4 files an hour' }) })
    expect(status).not.toBe(0)
    expect(stderr).toContain('The profile signs at most 4 files an hour')
    expect(existsSync(join(dir, 'setup-signed.exe'))).toBe(false)
  })

  it('a file it cannot read stops it before anything is asked of UCM', () => {
    const { status, stderr } = run(shell, 'not a program', { UNREADABLE: '1' })
    expect(status).not.toBe(0)
    expect(stderr).toContain('Unrecognized file type')
    expect(existsSync(join(dir, 'curl-called'))).toBe(false)
  })
})
