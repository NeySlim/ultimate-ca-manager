// Tailwind 4 run over a stylesheet as the Vite plugin runs it, for the class names given:
// its @import (relative or tailwindcss/...), @theme, @source and variants are all read.
import fs from 'fs'
import path from 'path'
import { createRequire } from 'module'
import { compile } from 'tailwindcss'

const TAILWIND = path.dirname(createRequire(import.meta.url).resolve('tailwindcss/package.json'))

async function loadStylesheet(id, base) {
  let file = path.resolve(base, id)
  if (id === 'tailwindcss') file = path.join(TAILWIND, 'index.css')
  else if (id.startsWith('tailwindcss/')) file = path.join(TAILWIND, id.slice('tailwindcss/'.length))
  return { path: file, base: path.dirname(file), content: fs.readFileSync(file, 'utf8') }
}

/** The CSS Tailwind writes for `file` when the sources hold `candidates`. */
export async function buildTailwindCss(file, candidates) {
  const compiler = await compile(fs.readFileSync(file, 'utf8'), { base: path.dirname(file), from: file, loadStylesheet })
  return compiler.build(candidates)
}
