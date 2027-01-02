// The CI's parts of the end-to-end suite: every spec file is in exactly one, whether measured or not
import { existsSync, readdirSync, readFileSync } from 'node:fs'
import { join } from 'node:path'

export type Part = { k: number; n: number }

// Playwright's own default testMatch
const SPEC = /\.(spec|test)\.[cm]?[jt]sx?$/
// These run alone, in this order, after the part's other specs (playwright.config): all on the last part
const ALONE = ['overview.spec.ts', 'settings-mtls-ca.spec.ts', 'backup-restore.spec.ts']
const WORKERS = 4

export function parsePart(value: string | undefined): Part | null {
  if (!value) return null
  const match = /^(\d+)\/(\d+)$/.exec(value)
  const [k, n] = match ? [Number(match[1]), Number(match[2])] : [0, 0]
  if (k < 1 || k > n) throw new Error(`UCM_E2E_PART: expected k/n, got ${value}`)
  return { k, n }
}

export function listSpecs(dir: string): string[] {
  return (readdirSync(dir, { recursive: true }) as string[])
    .map((file) => file.replaceAll('\\', '/'))
    .filter((file) => SPEC.test(file) && !file.startsWith('lab/') && !ALONE.includes(file))
    .sort()
}

// Longest first, each to the lightest part; an unmeasured spec weighs the median
export function dealSpecs(files: string[], weights: Map<string, number>, n: number): string[][] {
  const measured = [...weights.values()].sort((a, b) => a - b)
  const median = measured.length ? measured[Math.floor(measured.length / 2)] : 1
  const weigh = (file: string) => weights.get(file) ?? median
  const parts: string[][] = Array.from({ length: n }, () => [])
  // One worker plays the specs that run alone: the others of the last part wait as long
  const load = parts.map((_, i) => (i === n - 1 ? ALONE.reduce((sum, f) => sum + (weights.get(f) ?? 0), 0) * WORKERS : 0))
  for (const file of [...files].sort((a, b) => weigh(b) - weigh(a) || a.localeCompare(b))) {
    const lightest = load.indexOf(Math.min(...load))
    load[lightest] += weigh(file)
    parts[lightest].push(file)
  }
  return parts
}

function readWeights(path: string): Map<string, number> {
  const lines = readFileSync(path, 'utf8').split('\n').filter((line) => line.trim() && !line.startsWith('#'))
  return new Map(lines.map((line) => {
    const [seconds, file] = line.split(' ')
    return [file.replace(/^e2e\//, ''), Number(seconds)]
  }))
}

// What the part leaves to the others: anything the listing misses runs everywhere, never nowhere
export function specsOfOtherParts(dir: string, durations: string, { k, n }: Part): string[] {
  const weights = existsSync(durations) ? readWeights(durations) : new Map<string, number>()
  return dealSpecs(listSpecs(dir), weights, n).filter((_, i) => i !== k - 1).flat()
}
