/** Reads a stylesheet into flat rules, for the tests of the styles. */

function stripComments(src) {
  let out = ''
  for (let i = 0; i < src.length;) {
    const c = src[i]
    if (c === '"' || c === "'") {
      let j = i + 1
      while (j < src.length && src[j] !== c) j += src[j] === '\\' ? 2 : 1
      out += src.slice(i, j + 1); i = j + 1
    } else if (src.startsWith('/*', i)) {
      const j = src.indexOf('*/', i + 2)
      i = j < 0 ? src.length : j + 2
    } else { out += c; i++ }
  }
  return out
}

function blockEnd(src, start) {
  let depth = 0
  for (let i = start; i < src.length; i++) {
    const c = src[i]
    if (c === '"' || c === "'") {
      let j = i + 1
      while (j < src.length && src[j] !== c) j += src[j] === '\\' ? 2 : 1
      i = j; continue
    }
    if (c === '{') depth++
    else if (c === '}' && --depth === 0) return i
  }
  throw new Error('unbalanced braces')
}

/** Flat rules: { media, sel, body }; @media / @container / @supports blocks are flattened into `media`. */
export function parseRules(src, media = '', out = []) {
  if (!out.length && media === '') src = stripComments(src)
  let i = 0
  while (i < src.length) {
    const j = src.indexOf('{', i)
    if (j < 0) break
    const head = src.slice(i, j).trim()
    const k = blockEnd(src, j)
    const body = src.slice(j + 1, k)
    if (/^@(media|container|supports)/.test(head)) parseRules(body, head, out)
    else out.push({ media, sel: head, body: body.trim() })
    i = k + 1
  }
  return out
}

export function splitSelectors(sel) {
  const parts = []
  let depth = 0
  let cur = ''
  for (const c of sel) {
    if (c === '(' || c === '[') depth++
    if (c === ')' || c === ']') depth--
    if (c === ',' && depth === 0) { parts.push(cur.trim()); cur = '' } else cur += c
  }
  parts.push(cur.trim())
  return parts
}

/** `prop:value` declarations of a rule body, in order. */
export function declarations(body) {
  const out = []
  let depth = 0
  let cur = ''
  for (const c of `${body};`) {
    if (c === '(') depth++
    if (c === ')') depth--
    if (c === ';' && depth === 0) {
      const k = cur.indexOf(':')
      if (k > 0) out.push([cur.slice(0, k).trim(), cur.slice(k + 1).trim()])
      cur = ''
    } else cur += c
  }
  return out
}
