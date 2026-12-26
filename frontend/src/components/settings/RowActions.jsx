/**
 * The actions of an object in a settings list: the usual one by its name, the others in the common « … » menu.
 * action: { id, icon, label, onClick, write, disabled, title (why it is disabled), danger }.
 */
import { useTranslation } from 'react-i18next'
import { ActionMenu, Btn } from '../atelier'
import './settings.css'

export default function RowActions({ name, main, more = [] }) {
  const { t } = useTranslation()
  return (
    <span className="row-actions object-actions" onClick={(e) => e.stopPropagation()} role="presentation">
      {main && <Btn icon={main.icon} write={main.write || undefined} disabled={main.disabled || undefined} title={main.title} aria-label={`${main.label} ${name}`} data-row-action={main.id} onClick={main.onClick}>{main.label}</Btn>}
      <ActionMenu label={t('inspector.moreActions', { name })} name={name} items={more} />
    </span>
  )
}
