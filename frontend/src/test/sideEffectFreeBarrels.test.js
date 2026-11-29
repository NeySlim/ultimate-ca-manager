/**
 * The build declares some index.js barrels free of side effects, so Rolldown drops what the
 * entry does not import; a statement other than a re-export in one of them would be dropped silently.
 */
import { describe, it, expect } from 'vitest'
import { execFileSync } from 'child_process'
import fs from 'fs'
import path from 'path'

const frontendDir = path.resolve(__dirname, '../..')
const srcDir = path.join(frontendDir, 'src')

// The rules as vite resolves them for a build, read in a plain node process
function sideEffectFreeTests() {
  const script = `
    const { resolveConfig } = await import('vite')
    const c = await resolveConfig({ configFile: 'vite.config.js', logLevel: 'silent' }, 'build', 'production')
    const rules = c.build.rolldownOptions?.treeshake?.moduleSideEffects || []
    process.stdout.write(JSON.stringify(rules.filter(r => r.sideEffects === false)
      .map(r => [r.test.source, r.test.flags])))`
  const out = execFileSync(process.execPath, ['--input-type=module', '-e', script], { cwd: frontendDir, encoding: 'utf8' })
  return JSON.parse(out).map(([source, flags]) => new RegExp(source, flags))
}

// Statement types of each file, as the build's own parser reads them
function statementTypes(files) {
  const script = `
    const { parseAst } = await import('vite')
    const fs = await import('fs')
    const files = JSON.parse(process.argv[1])
    process.stdout.write(JSON.stringify(files.map(f => parseAst(fs.readFileSync(f, 'utf8')).body
      .map(n => n.type === 'ExportNamedDeclaration' && n.source && !n.declaration ? 'reexport'
        : n.type === 'ExportAllDeclaration' ? 'reexport' : n.type))))`
  const out = execFileSync(process.execPath, ['--input-type=module', '-e', script, JSON.stringify(files)],
    { cwd: frontendDir, encoding: 'utf8' })
  return JSON.parse(out)
}

function filesUnder(dir) {
  return fs.readdirSync(dir, { withFileTypes: true }).flatMap((e) => {
    const p = path.join(dir, e.name)
    return e.isDirectory() ? filesUnder(p) : [p]
  })
}

describe('barrels declared free of side effects', () => {
  const tests = sideEffectFreeTests()
  const listed = filesUnder(srcDir).filter((f) => tests.some((t) => t.test(f)))

  it('covers the barrels of the entry and never the i18n setup', () => {
    const rel = listed.map((f) => path.relative(srcDir, f).split(path.sep).join('/')).sort()
    expect(rel).toEqual([
      'components/atelier/index.js', 'components/help/index.js', 'components/index.js',
      'components/overview/index.js', 'components/work/index.js', 'contexts/index.js',
      'hooks/index.js', 'services/index.js',
    ])
    expect(tests.some((t) => t.test(path.join(srcDir, 'i18n', 'index.js')))).toBe(false)
  }, 20000)

  it('holds only re-exports', () => {
    const types = statementTypes(listed)
    listed.forEach((file, i) => {
      expect(types[i].length).toBeGreaterThan(0)
      expect(types[i].filter((t) => t !== 'reexport'), path.relative(srcDir, file)).toEqual([])
    })
  }, 20000)
})
