/**
 * The step bar of a dialog in steps (the mockup's issueDialog() `.steps`): an ordered list, the
 * current step `.step.active` with aria-current="step", a step done ticked and, with `onGo`, a
 * button back to it; a step ahead is plain text. `current` and onGo's argument are 0-based.
 */
import { useTranslation } from 'react-i18next'
import { Icon } from './Icon'

export function Steps({ steps, current, onGo, label }) {
  const { t } = useTranslation()
  return (
    <ol className="steps" aria-label={label}>
      {steps.map((step, i) => {
        const done = i < current
        const body = (
          <>
            <span className="step-num">{done ? <Icon name="check" /> : String(i + 1)}</span>
            <span className="step-label">{step.label}</span>
            {done && <span className="sr-only">{' '}{t('atelier.stepDone')}</span>}
          </>
        )
        return (
          <li key={step.id ?? i} className={i === current ? 'step active' : 'step'} aria-current={i === current ? 'step' : undefined}>
            {i > 0 && <Icon name="right" />}
            {done && onGo ? <button type="button" className="step-go" onClick={() => onGo(i)}>{body}</button> : body}
          </li>
        )
      })}
    </ol>
  )
}

export default Steps
