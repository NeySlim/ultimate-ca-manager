/**
 * A translated text of several lines, drawn as the list it is: numbered when its lines are (« 1. … »),
 * the line before the first number staying above it.
 */
const NUMBER = /^\d+\.\s+/

export function TextLines({ text, className = '' }) {
  const lines = String(text).split('\n').map((l) => l.trim()).filter(Boolean)
  const numbered = lines.some((l) => NUMBER.test(l))
  const List = numbered ? 'ol' : 'ul'
  const items = numbered ? lines.filter((l) => NUMBER.test(l)) : lines
  return (
    <>
      {lines.filter((l) => !items.includes(l)).map((l) => <span key={l} className="text-lines-lead">{l}</span>)}
      <List className={`text-lines ${className}`.trim()}>
        {items.map((l) => <li key={l}>{l.replace(NUMBER, '')}</li>)}
      </List>
    </>
  )
}

export default TextLines
