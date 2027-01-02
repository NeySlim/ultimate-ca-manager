// The CI plays the end-to-end suite in parts (UCM_E2E_PART=k/n): together they are the whole suite, once
import { execFileSync } from 'node:child_process'
import { mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'
import { dealSpecs, listSpecs, parsePart, specsOfOtherParts } from '../../e2e/support/parts'

const root = join(__dirname, '../..')
const N = Number(/UCM_E2E_PART: \$\{\{ matrix\.part \}\}\/(\d+)/.exec(
  readFileSync(join(root, '../.github/workflows/tests.yml'), 'utf8'))[1])

function list(part) {
  const env = { ...process.env, UCM_E2E_MANAGED: '1', UCM_LAB: '', UCM_E2E_PART: part }
  const out = execFileSync(join(root, 'node_modules/.bin/playwright'), ['test', '--list'],
    { cwd: root, env, encoding: 'utf8', maxBuffer: 32 * 1024 * 1024 })
  return out.split('\n').filter((line) => /^\s+\[[\w-]+\] ›/.test(line)).map((line) => line.trim())
}

describe('end-to-end parts', () => {
  it('deals every spec file once, whatever the number of parts', () => {
    const files = listSpecs(join(root, 'e2e'))
    for (const n of [1, 2, 3, 5]) {
      expect(dealSpecs(files, new Map(), n).flat().sort()).toEqual([...files].sort())
    }
  })

  it('deals a spec added later, in a subdirectory too, and leaves lab out', () => {
    const dir = mkdtempSync(join(tmpdir(), 'ucm-parts-'))
    try {
      mkdirSync(join(dir, 'more'))
      mkdirSync(join(dir, 'lab'))
      for (const f of ['a.spec.ts', 'new.spec.ts', 'more/b.test.ts', 'lab/c.spec.ts', 'helper.ts',
        'overview.spec.ts', 'backup-restore.spec.ts', 'settings-mtls-ca.spec.ts']) writeFileSync(join(dir, f), '')
      const files = listSpecs(dir)
      expect(files).toEqual(['a.spec.ts', 'more/b.test.ts', 'new.spec.ts'])
      const other = [1, 2].map((k) => specsOfOtherParts(dir, join(dir, 'none'), { k, n: 2 }))
      expect(other.flat().sort()).toEqual(files)
    } finally {
      rmSync(dir, { recursive: true, force: true })
    }
  })

  it('weighs the parts within 10% of each other, the serial projects counted in the last', () => {
    const weights = new Map(readFileSync(join(root, '../scripts/ci/e2e-durations.txt'), 'utf8').split('\n')
      .filter((line) => line && !line.startsWith('#')).map((line) => [line.split(' ')[1].replace('e2e/', ''), Number(line.split(' ')[0])]))
    const present = new Set(readdirSync(join(root, 'e2e'), { recursive: true }))
    expect([...weights.keys()].filter((f) => !present.has(f))).toEqual([])
    const parts = dealSpecs(listSpecs(join(root, 'e2e')), weights, N)
    const totals = parts.map((part) => part.reduce((sum, f) => sum + (weights.get(f) ?? 0), 0))
    totals[N - 1] += 4 * (weights.get('overview.spec.ts') + weights.get('settings-mtls-ca.spec.ts') + weights.get('backup-restore.spec.ts'))
    expect(Math.max(...totals)).toBeLessThanOrEqual(Math.min(...totals) * 1.1)
  })

  it('refuses a part that is not k/n', () => {
    expect(parsePart(undefined)).toBeNull()
    expect(parsePart('')).toBeNull()
    for (const bad of ['0/3', '4/3', '1', 'a/b']) expect(() => parsePart(bad)).toThrow('UCM_E2E_PART')
  })

  it('lists, over the parts, exactly the tests of the whole suite, each once', () => {
    const whole = list('')
    const parts = Array.from({ length: N }, (_, i) => list(`${i + 1}/${N}`))
    expect(whole.length).toBeGreaterThan(900)
    expect(parts.flat().sort()).toEqual([...whole].sort())
    // The projects that change the instance stay together, on the last part
    const serial = (tests) => tests.filter((t) => /^\[(overview|mtls|restore)\]/.test(t))
    expect(serial(parts[N - 1])).toEqual(serial(whole))
    expect(parts.slice(0, -1).flatMap(serial)).toEqual([])
  }, 120_000)
})
