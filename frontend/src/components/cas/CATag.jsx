/**
 * The free tag of a CA (#499): its field with the known tags suggested, the filter of the lists
 * (nothing while no CA carries one) and the chip of a node. It sorts, it grants nothing.
 */
import { useEffect, useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { casService } from '../../services'
import { Icon } from '../atelier/Icon'
import { Input } from '../atelier/Form'
import { FilterSelect } from '../atelier/Toolbar'
import { sameTag, tagsOf } from '../../lib/caTags'

export const TAG_MAX = 64
// A stored tag is never blank: this option value cannot be one
const UNTAGGED = ' '

export function CATagField({ id, value, onChange, tags = [], hint, ...rest }) {
  const { t } = useTranslation()
  const auto = useId()
  const listId = `${id ?? auto}-known`
  return (
    // Firefox shows no suggestion of a list on a field whose autocomplete is off
    <Input id={id} label={t('cas.tag.label')} value={value} maxLength={TAG_MAX} list={listId} autoComplete="on"
      hint={hint ?? t('cas.tag.hint')} onChange={(e) => onChange(e.target.value)}
      after={<datalist id={listId}>{tags.map((tag) => <option key={tag} value={tag} />)}</datalist>} {...rest} />
  )
}

/** The field of a dialog that holds no CA list: it reads the tags the account may see, or suggests none. */
export function CATagImportField(props) {
  const { t } = useTranslation()
  const [tags, setTags] = useState([])
  useEffect(() => {
    let live = true
    const read = async () => {
      try {
        const res = await casService.getAll({ reuse: true })
        if (live) setTags(tagsOf(res?.data))
      } catch { /* the tag is typed without a suggestion */ }
    }
    read()
    return () => { live = false }
  }, [])
  return <CATagField tags={tags} hint={t('cas.tag.importHint')} {...props} />
}

/** value: null (every CA), '' (no tag) or a tag, one no CA carries any more included. */
export function CATagFilter({ id, label, allLabel, tags, value, onChange }) {
  const { t } = useTranslation()
  if (!tags.length) return null
  const known = value ? tags.find((tag) => sameTag(tag, value)) : undefined
  const shown = value && !known ? [value, ...tags] : tags
  return (
    <FilterSelect id={id} label={label} value={value == null ? '' : value === '' ? UNTAGGED : known || value}
      onChange={(v) => onChange(v === '' ? null : v === UNTAGGED ? '' : v)}
      options={[{ value: '', label: allLabel }, ...shown.map((tag) => ({ value: tag, label: tag })), { value: UNTAGGED, label: t('cas.tag.untagged') }]} />
  )
}

export function CATagChip({ ca }) {
  const { t } = useTranslation()
  if (!ca.effective_tag) return null
  const title = t('table.filterChip', { label: t('cas.tag.label'), value: `${ca.effective_tag}${ca.tag_inherited ? ` (${t('cas.tag.inherited')})` : ''}` })
  return <span className="chip ca-tag" data-mark="tag" title={title}><Icon name="tag" /><span>{ca.effective_tag}</span></span>
}
