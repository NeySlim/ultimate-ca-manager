/**
 * Where a field's hint goes: one line of one or two short sentences (a format, a unit, an example)
 * stays under the field; anything longer waits in the « ? » bubble beside the label. A hint that is not plain text
 * (a link, a code sample) stays under the field unless the page asks otherwise.
 */

// One line at a field's width: 80 columns, a character of a wide script (CJK, kana, hangul) taking two
export const SHORT_HINT_COLUMNS = 80
const WIDE = /[ᄀ-ᅟ⺀-꓏가-힣豈-﫿︰-﹏＀-｠￠-￦]/u
// A sentence that ends and another that follows: « . », « ! », « ? » or the ideographic stop, then text
const SENTENCE_END = /(?:[.!?](?=\s+\S)|[。！？](?=\S))/gu

const columns = (text) => [...text].reduce((n, ch) => n + (WIDE.test(ch) ? 2 : 1), 0)

export function isShortHint(text) {
  const s = String(text).trim()
  return !s.includes('\n') && columns(s) <= SHORT_HINT_COLUMNS && (s.match(SENTENCE_END) || []).length <= 1
}

/** True when the hint goes to the bubble: `mode` « tip » or « inline » forces it, else the rule above. */
export function hintAsTip(hint, mode) {
  if (hint == null || hint === false || hint === '') return false
  if (mode === 'tip') return true
  if (mode === 'inline') return false
  if (typeof hint !== 'string' && typeof hint !== 'number') return false
  return !isShortHint(hint)
}

/** The words of a label drawn as nodes (a label with its « optional » mark), for the bubble button's name. */
export function textOf(node) {
  if (node == null || typeof node === 'boolean') return ''
  if (typeof node === 'string' || typeof node === 'number') return String(node)
  if (Array.isArray(node)) return node.map(textOf).join('')
  // A label drawn by a component (AdminLockLabel) carries its words in text, not in children
  return node.props ? textOf(node.props.text ?? node.props.children) : ''
}
