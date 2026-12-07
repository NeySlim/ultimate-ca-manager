/** A refusal of the CA/Browser Forum mode (#483): what refused, then one line per violation. */
import { Icon } from '../atelier/Icon'
import { brSection, findingLabel } from '../../lib/cabf'

/** One entry per violation: its section in a column of its own, its sentence, then its code. */
export function CabfViolations({ violations, t }) {
  return (
    <ul className="cabf-violations">
      {violations.map((v, i) => (
        <li key={`${v.code}-${i}`}>
          <span className="mono cabf-section">{brSection(v.section)}</span>
          <span>
            <span className="cabf-text">{findingLabel(v, t)}</span>
            {v.code && <span className="mono cabf-code">{v.code}</span>}
          </span>
        </li>
      ))}
    </ul>
  )
}

export function CabfRefusal({ refusal, t, testId = 'cabf-refusal', className = 'notice bad' }) {
  return (
    <div className={className} role="alert" data-testid={testId}>
      <Icon name="warning" />
      <span>
        <strong>{t('cabf.refused.head', { version: refusal.brVersion })}</strong>
        <CabfViolations violations={refusal.violations} t={t} />
      </span>
    </div>
  )
}
