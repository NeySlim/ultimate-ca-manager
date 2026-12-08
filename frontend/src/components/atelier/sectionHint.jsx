import { HelpTip } from './HelpTip'
import { hintAsTip } from './hintRule'

/**
 * A section of a form (a fieldset) and its introduction: under the legend when short, in the « ? »
 * beside it when long. Spread `props` on the fieldset, then draw `legend` and `intro` first in it.
 */
export function sectionHint({ id, legend, hint, hintMode, hintId = `hint-${id}`, legendId = `legend-${id}` }) {
  const tip = hintAsTip(hint, hintMode)
  return {
    tip,
    props: { 'aria-describedby': hint ? hintId : undefined, 'aria-labelledby': tip ? legendId : undefined },
    legend: <legend>{tip ? <><span id={legendId}>{legend}</span><HelpTip id={hintId} label={legend}>{hint}</HelpTip></> : legend}</legend>,
    intro: hint && !tip ? <small id={hintId}>{hint}</small> : null,
  }
}
