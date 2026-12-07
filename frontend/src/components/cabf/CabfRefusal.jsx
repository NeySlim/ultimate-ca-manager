/** A refusal of the CA/Browser Forum mode (#483): what refused, then one line per violation. */
import { Icon } from '../atelier/Icon'
import { brSection } from '../../lib/cabf'

/** One line per violation: its section, its text, its code. */
export function CabfViolations({ violations }) {
  return (
    <ul className="cabf-violations">
      {violations.map((v, i) => (
        <li key={`${v.code}-${i}`}>
          {brSection(v.section) && <span className="mono cabf-section">{brSection(v.section)}</span>}
          <span>{v.message}</span>
          {v.code && <span className="mono muted small">{v.code}</span>}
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
        <CabfViolations violations={refusal.violations} />
      </span>
    </div>
  )
}
