/** What the parts of the issue form share: a field's error, its hint under it or in the « ? », its ids. */
import { Icon } from '../../../components/atelier/Icon'
import { HelpTip } from '../../../components/atelier/HelpTip'
import { hintAsTip } from '../../../components/atelier/hintRule'
import { sectionHint } from '../../../components/atelier/sectionHint'

export function FieldError({ id, message }) {
  if (!message) return null
  return <p className="field-error" id={id}><Icon name="warning" /><span>{message}</span></p>
}

/** `id` names a field in this form, `errors` its refusals: the props and hints built from them. */
export function fieldHelpers(id, errors) {
  const describedBy = (...ids) => ids.filter(Boolean).join(' ') || undefined
  const errorProps = (key, hint, ...more) => ({
    'aria-invalid': errors[key] ? 'true' : undefined,
    'aria-describedby': describedBy(hint && id(hint), ...more, errors[key] && id(`err-${key}`)),
  })
  // A hint under its field when short, in the « ? » beside its label when long (hintRule); the id stays the same
  const head = (key, label, hint, labelEl, mode) => (hintAsTip(hint, mode)
    ? <span className="field-head">{labelEl}<HelpTip id={id(key)} label={label}>{hint}</HelpTip></span>
    : labelEl)
  const below = (key, hint, mode) => (hintAsTip(hint, mode) ? null : <small id={key ? id(key) : undefined}>{hint}</small>)
  const sec = (key, legend, hint) => sectionHint({ legend, hint, hintId: id(key), legendId: id(`${key}-legend`) })
  return { head, below, sec, errorProps }
}
