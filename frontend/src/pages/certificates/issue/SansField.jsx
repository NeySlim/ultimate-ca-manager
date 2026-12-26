/** The alternative names of the issue form: one row per name, and what the common name adds by itself. */
import { Icon } from '../../../components/atelier/Icon'
import { P, SAN_LABEL, SAN_PLACEHOLDER, SAN_TYPES } from './issueForm'
import { FieldError, fieldHelpers } from './fields'

export function SansField({ form, autoSans, wildcardBase, enforcedSanTypes, csrMode, serverType }) {
  const { id, t, d, set, errors, setErrors, clearError, focusLater } = form
  const updateSan = (i, patch) => { clearError(`san-${i}`); set((prev) => ({ sans: prev.sans.map((s, j) => (j === i ? { ...s, ...patch } : s)) })) }
  const sanTypeOptions = (current) => {
    const allowed = enforcedSanTypes || SAN_TYPES
    return [...new Set([...allowed, current])]
  }
  // A new row takes the focus; a removed one hands it to its neighbour, or to the add button
  const addSan = () => {
    const n = d.sans.length
    setErrors({})
    set((prev) => ({ sans: [...prev.sans, { type: (enforcedSanTypes || SAN_TYPES)[0], value: '' }] }))
    focusLater(`san-value-${n}`)
  }
  const removeSan = (i) => {
    const left = d.sans.length - 1
    setErrors({})
    set((prev) => ({ sans: prev.sans.filter((_, j) => j !== i) }))
    focusLater(left ? `san-value-${Math.min(i, left - 1)}` : 'san-add')
  }
  const { sec, errorProps } = fieldHelpers(id, errors)
  const types = (enforcedSanTypes || SAN_TYPES).map((s) => SAN_LABEL[s]).join(', ')
  const included = autoSans.map((s) => `${SAN_LABEL[s.type]} ${s.value}`).join(', ')
  const sanHint = [csrMode ? t(`${P}sansCsrHint`) : t(enforcedSanTypes ? `${P}sansHintEnforced` : `${P}sansHint`, { types }),
    !csrMode && !included && serverType && t(`${P}sansCnCounts`)].filter(Boolean).join(' ')
  const sanHead = sec('hint-san', t(`${P}sansLegend`), sanHint)
  return (
    <fieldset className="field full" {...sanHead.props}>
      {sanHead.legend}
      {sanHead.tip ? (included && !csrMode && <small data-testid="auto-sans">{t(`${P}autoIncluded`, { list: included })}</small>) : (
        <small id={id('hint-san')}>
          {sanHint}
          {!csrMode && included && <span data-testid="auto-sans"> {t(`${P}autoIncluded`, { list: included })}</span>}
        </small>
      )}
      <div className="row-list">
        {d.sans.map((s, i) => (
          <div className="san-row" key={i}>
            <label className="sr-only" htmlFor={id(`san-type-${i}`)}>{t(`${P}sanType`, { n: i + 1 })}</label>
            <select id={id(`san-type-${i}`)} value={s.type} onChange={(e) => updateSan(i, { type: e.target.value })}>
              {sanTypeOptions(s.type).map((type) => (
                <option key={type} value={type}>
                  {enforcedSanTypes && !enforcedSanTypes.includes(type) ? t(`${P}sanNotAllowed`, { type: SAN_LABEL[type] }) : SAN_LABEL[type]}
                </option>
              ))}
            </select>
            <label className="sr-only" htmlFor={id(`san-value-${i}`)}>{t(`${P}sanValue`, { n: i + 1 })}</label>
            <input id={id(`san-value-${i}`)} value={s.value} placeholder={SAN_PLACEHOLDER[s.type]} autoComplete="off" spellCheck="false"
              {...errorProps(`san-${i}`, 'hint-san')} onChange={(e) => updateSan(i, { value: e.target.value })} />
            <button type="button" className="icon-btn" aria-label={t(`${P}removeSan`, { n: i + 1 })} onClick={() => removeSan(i)}>
              <Icon name="close" />
            </button>
            <FieldError id={id(`err-san-${i}`)} message={errors[`san-${i}`]} />
          </div>
        ))}
      </div>
      <button type="button" id={id('san-add')} className="btn quiet add-row" onClick={addSan}>
        <Icon name="plus" />{t(`${P}addSan`)}
      </button>
      {wildcardBase && (
        <div className="row-actions">
          <button type="button" className="text-link"
            onClick={() => set((prev) => ({ sans: [...prev.sans.filter((s) => s.value.trim()), { type: 'dns', value: wildcardBase }] }))}>
            {t(`${P}addBaseDomain`, { domain: wildcardBase })}
          </button>
        </div>
      )}
    </fieldset>
  )
}
