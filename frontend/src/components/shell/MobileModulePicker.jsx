/** Phone-width picker, the mockup's select.mobile-nav: the main pages, then the groups of the Modules menu. */
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router'
import { barIdOf, isVisible, menuGroupsFor, menuLabelKey, moduleById, MAIN_IDS } from '../../navigation/registry'

export function MobileModulePicker({ can, activeId }) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const groups = menuGroupsFor(can)
  const main = MAIN_IDS.map(moduleById).filter(m => m && isVisible(m, can))
  const current = activeId === '' ? 'dashboard' : barIdOf(activeId)
  const inMain = main.find(m => m.id === current)
  const listed = !!inMain || groups.some(g => g.modules.some(m => m.id === current))
  // A label longer than the select ends in an ellipsis (adjust.css): its title names it whole
  const shown = inMain ? t(inMain.barKey) : listed ? t(menuLabelKey(moduleById(current))) : t('shell.navigate')
  return (
    <select
      className="mobile-nav"
      id="mobile-nav"
      aria-label={t('shell.navigate')}
      title={shown}
      value={listed ? current : ''}
      onChange={(e) => {
        const mod = moduleById(e.target.value)
        if (mod) navigate(mod.path)
      }}
    >
      {!listed && <option value="" disabled>{t('shell.navigate')}</option>}
      {main.map(m => <option key={m.id} value={m.id}>{t(m.barKey)}</option>)}
      {groups.map(g => (
        <optgroup key={g.id} label={t(g.labelKey)}>
          {g.modules.map(m => <option key={m.id} value={m.id}>{t(menuLabelKey(m))}</option>)}
        </optgroup>
      ))}
    </select>
  )
}
