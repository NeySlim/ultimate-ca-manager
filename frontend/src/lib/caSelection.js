import { formatDate } from './utils'

/**
 * Which CAs a signing picker may offer: a revoked CA, one under a revoked
 * ancestor, one still waiting for its certificate, one taken offline or one
 * without a usable key cannot sign, and the server refuses it at submission
 * (review of #343, #348).
 */
export const canSignNow = (ca) => !!ca
  && !ca.revoked && ca.status !== 'Revoked'
  && !ca.revoked_in_chain
  && !ca.pending && ca.status !== 'Pending'
  && !ca.offline
  && (!!ca.has_private_key || !!ca.uses_hsm)

export const signingCas = (cas) => (cas || []).filter(canSignNow)

/** How many CAs a signing picker leaves out, so it can say so instead of hiding them (#426). */
export const unlistedSigningCas = (cas) => (cas || []).length - signingCas(cas).length

/**
 * The CAs a picker shows: those able to sign now, plus the one currently
 * selected when it no longer is, so a saved setting keeps showing its CA
 * instead of a blank field (the server re-judges the CA only when it changes).
 */
export const pickerCas = (cas, ...selected) => {
  const wanted = new Set(selected.filter(Boolean).map(String))
  const out = signingCas(cas)
  for (const ca of cas || []) {
    if (!out.includes(ca) && (wanted.has(String(ca.id)) || (ca.refid && wanted.has(String(ca.refid))))) out.push(ca)
  }
  return out
}

/** How many CAs a picker built with pickerCas leaves out (#426). */
export const unlistedPickerCas = (cas, ...selected) => (cas || []).length - pickerCas(cas, ...selected).length

/** A CA whose key SCEP can decrypt with: RSA, held in software (an unknown key type is not ruled out). */
const scepCanDecrypt = (ca) => !ca.uses_hsm && (!ca.key_type || /^RSA\b/.test(ca.key_type))

/** pickerCas for SCEP, which also refuses a CA it cannot decrypt the request envelope with. */
export const scepPickerCas = (cas, ...selected) => {
  const wanted = new Set(selected.filter(Boolean).map(String))
  return pickerCas(cas, ...selected).filter(ca =>
    scepCanDecrypt(ca) || wanted.has(String(ca.id)) || (ca.refid && wanted.has(String(ca.refid))))
}

export const unlistedScepPickerCas = (cas, ...selected) => (cas || []).length - scepPickerCas(cas, ...selected).length

/**
 * The CAs a trust-anchor picker shows: any CA holding a certificate that is not
 * revoked, with or without its key and offline or not, plus the saved one.
 */
export const anchorPickerCas = (cas, ...selected) => {
  const wanted = new Set(selected.filter(Boolean).map(String))
  return (cas || []).filter(ca => (!ca.pending && ca.status !== 'Pending'
    && !ca.revoked && ca.status !== 'Revoked' && !ca.revoked_in_chain)
    || wanted.has(String(ca.id)) || (ca.refid && wanted.has(String(ca.refid))))
}

/** A CA held without its private key, a root imported on its own included: it cannot sign (#426). */
export const holdsNoKey = (ca) => !!ca?.certificate_only && !ca?.pending && !ca?.offline

/**
 * Whether the "certificate only" state is worth a banner and a key import:
 * a CA created by signing an external request, or an intermediate held
 * without its key. A trust-store root imported on purpose without a key is
 * not one (#348).
 */
export const needsKeyImport = (ca) => holdsNoKey(ca)
  && (ca?.imported_from === 'csr_signed' || ca?.is_root === false || ca?.type === 'intermediate')

const isChosen = (selected) => {
  const wanted = new Set(selected.filter(Boolean).map(String))
  return (ca) => wanted.has(String(ca.id)) || (!!ca.refid && wanted.has(String(ca.refid)))
}

/**
 * What a manual issuance picker lists out of ``list``: a CA its operator hides
 * (#430) only on request, or when it is the CA already chosen (by id or refid).
 */
export const listedForIssuance = (list, showHidden, ...selected) => {
  const chosen = isChosen(selected)
  return (list || []).filter(ca => showHidden || !ca.issuance_hidden || chosen(ca))
}

/** How many CAs of ``list`` an issuance picker keeps behind its "show hidden" link (#430). */
export const hiddenFromIssuance = (list, ...selected) => {
  const chosen = isChosen(selected)
  return (list || []).filter(ca => ca.issuance_hidden && !chosen(ca)).length
}

const parentOfCa = (ca, byId, byRef) => {
  if (ca.parent_id != null && byId.has(String(ca.parent_id))) return byId.get(String(ca.parent_id))
  return ca.caref ? byRef.get(String(ca.caref)) : undefined
}

const caIndex = (cas) => ({
  byId: new Map((cas || []).map(c => [String(c.id), c])),
  byRef: new Map((cas || []).filter(c => c.refid).map(c => [String(c.refid), c])),
})

/**
 * How a CA reads in a picker: its depth below the root known to UCM and its parent.
 * `level` is 1 for a root, 2 for its children (as the CA tree numbers), null when the chain
 * does not reach a root (parent outside UCM or unreadable, loop). `index` is a caIndex of `cas`.
 */
export const caPlacement = (ca, cas, index = caIndex(cas)) => {
  const { byId, byRef } = index
  const isRoot = (c) => c.is_root === true || c.type === 'root'
  const parent = isRoot(ca) ? undefined : parentOfCa(ca, byId, byRef)
  let level = 1
  let cur = ca
  const seen = new Set()
  while (!isRoot(cur)) {
    if (seen.has(cur.id)) { level = null; break }
    seen.add(cur.id)
    const up = parentOfCa(cur, byId, byRef)
    if (!up) { level = null; break }
    level += 1
    cur = up
  }
  return { root: isRoot(ca), level, parent }
}

/**
 * Labels for a CA picker: "Name (Root)", "Name (Intermediate, level 2)", the parent's
 * name when two listed CAs share a name, then "valid until <date>" and "#id" while two
 * listed labels are still the same (#492). `all` is the full list the levels are read
 * from, `listed` what the picker shows, `nameOf` the page's own name.
 */
export const caOptionLabeler = (t, all, listed, nameOf) => {
  const index = caIndex(all)
  const counts = new Map()
  for (const ca of listed || []) counts.set(nameOf(ca), (counts.get(nameOf(ca)) || 0) + 1)
  const parts = (ca) => {
    const name = nameOf(ca)
    const { root, level, parent } = caPlacement(ca, all, index)
    const kind = root ? t('cas.level.root')
      : level ? t('cas.level.intermediateN', { level }) : t('cas.level.intermediate')
    const under = !root && parent && counts.get(name) > 1 ? nameOf(parent) : null
    return { name, kind, parent: under }
  }
  const text = (p, date) => {
    if (date) {
      return p.parent
        ? t('cas.level.optionUnderUntil', { ...p, date })
        : t('cas.level.optionUntil', { ...p, date })
    }
    return p.parent ? t('cas.level.optionUnder', p) : t('cas.level.option', p)
  }
  // formatDate answers '-' for a date it cannot read: no date then, the id tells them apart
  const dateOf = (ca) => {
    const d = ca.valid_to ? formatDate(ca.valid_to, { time: false }) : null
    return d && d !== '-' ? d : null
  }
  const key = (ca) => String(ca.id)
  const pieces = new Map((listed || []).map(ca => [key(ca), parts(ca)]))
  const tally = (labels) => {
    const n = new Map()
    for (const l of labels.values()) n.set(l, (n.get(l) || 0) + 1)
    return n
  }
  const base = new Map((listed || []).map(ca => [key(ca), text(pieces.get(key(ca)))]))
  const baseN = tally(base)
  const dated = new Map((listed || []).map(ca => {
    const date = dateOf(ca)
    const l = baseN.get(base.get(key(ca))) > 1 && date ? text(pieces.get(key(ca)), date) : base.get(key(ca))
    return [key(ca), l]
  }))
  const datedN = tally(dated)
  const final = new Map((listed || []).map(ca => {
    const l = dated.get(key(ca))
    const clash = datedN.get(l) > 1 || (baseN.get(base.get(key(ca))) > 1 && !dateOf(ca))
    return [key(ca), clash ? t('cas.level.withId', { label: l, id: ca.id }) : l]
  }))
  return (ca) => final.get(key(ca)) ?? text(parts(ca))
}

/** ``list`` with a ``levelLabel`` on each CA: the text a picker option shows (see caOptionLabeler). */
export const withLevels = (t, all, list, nameOf) => {
  const label = caOptionLabeler(t, all, list, nameOf)
  return (list || []).map(ca => ({ ...ca, levelLabel: label(ca) }))
}
