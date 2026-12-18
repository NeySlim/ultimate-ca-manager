// A CA the import completed opens as a CA it created (#504)
const KINDS = [['ca', 'cas'], ['ca', 'completed_cas'], ['certificate', 'certificates'], ['csr', 'csrs']]

// The one object a Smart Import created, or null when it created none or several
export function soleImported(result) {
  // A failed import is rolled back, even the ids it lists
  if (!result || result.success === false) return null
  const ids = result?.imported_ids || {}
  const found = KINDS.flatMap(([type, key]) => (ids[key] || []).map((id) => ({ type, id })))
  return found.length === 1 ? found[0] : null
}

// Cross-certificates a Smart Import attached to a held root, or left out because it could not (#400)
export function crossSummary(result) {
  const details = result?.warning_details || []
  return {
    attached: details.filter(d => d.code === 'cross_certificate_attached').length,
    skipped: details.filter(d => d.code === 'cross_certificate_skipped').length,
  }
}

// The server's warnings, the keyless duplicate a completed CA found (#504) in the page language
export function translatedWarnings(data, t) {
  const duplicates = (data?.warning_details || []).filter(d => d.code === 'keyless_duplicate_ca')
  return (data?.warnings || []).map((w) => {
    const d = duplicates.find(x => x.message === w)
    return d ? t('cas.keylessDuplicate', { name: d.duplicate_name, id: d.duplicate_id }) : w
  })
}

// A CA left without a parent whose signature cannot be checked here; the parent is named only
// when the server does, within the reader's read:cas scope
export function unverifiableParentText(p, t) {
  return p?.candidate
    ? t('import.unverifiableParent', { ca: p.ca_name, parent: p.candidate.name, algorithm: p.algorithm })
    : t('import.unverifiableParentUnnamed', { ca: p?.ca_name, algorithm: p?.algorithm })
}
