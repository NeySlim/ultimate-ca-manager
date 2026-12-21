/**
 * Two source files whose names differ only by case (SslBatchSave.jsx and sslBatchSave.js) resolve
 * to each other on Windows and macOS, where the build then fails or takes the wrong file.
 */
import { readdirSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'
import { describe, expect, it } from 'vitest'

const SRC = join(__dirname, '..')

const files = (dir) => readdirSync(dir).flatMap((name) => {
  const path = join(dir, name)
  return statSync(path).isDirectory() ? files(path) : [path]
})

describe('source file names', () => {
  it('never differ from another file only by case, extension aside', () => {
    const seen = new Map()
    const clashes = []
    for (const path of files(SRC)) {
      const rel = relative(SRC, path).replace(/\\/g, '/')
      const key = rel.replace(/\.[^./]+$/, '').toLowerCase()
      if (seen.has(key) && seen.get(key).replace(/\.[^./]+$/, '') !== rel.replace(/\.[^./]+$/, '')) {
        clashes.push(`${seen.get(key)} and ${rel}`)
      }
      seen.set(key, rel)
    }
    expect(clashes).toEqual([])
  })
})
