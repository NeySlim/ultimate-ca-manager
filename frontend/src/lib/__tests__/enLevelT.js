import en from '../../i18n/locales/en.json'

/** A t() that answers the cas.level.* strings from the English file and echoes any other key. */
export const levelT = (key, o = {}) => {
  const text = key.startsWith('cas.level.') ? en.cas.level[key.slice('cas.level.'.length)] : null
  return text ? text.replace(/\{\{(\w+)\}\}/g, (_, k) => o[k]) : key
}
