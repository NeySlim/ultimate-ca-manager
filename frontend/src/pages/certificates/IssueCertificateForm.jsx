/**
 * The issue form of the Atelier, in two steps: Configure, then Review.
 * Review reads the request about to be sent (describeRequest), and Issue is only there.
 * A form closed without issuing keeps its draft for the next opening.
 */
import { useState, useEffect, useLayoutEffect, useMemo, useRef, useId } from 'react'
import { Icon } from '../../components/atelier/Icon'
import { Steps as StepBar } from '../../components/atelier/Steps'
import { hintAsTip } from '../../components/atelier/hintRule'
import { PrefillFromFile } from '../../components/PrefillFromFile'
import { DAY_SECONDS, daysDuration, durationProblem, durationSeconds } from '../../lib/duration'
import { templatesService, ekuService, toolsService, csrsService } from '../../services'
import { getAutoSansFromCn } from '../../lib/sanValidate'
import { caOptionLabeler, hiddenFromIssuance, listedForIssuance, signingCas, unlistedSigningCas } from '../../lib/caSelection'
import { daysRemaining, formatDate } from '../../lib/utils'
import { isNoExpiry } from '../../lib/expiry'
import { dnLabel } from '../../lib/dnLabel'
import { ISSUE_KEY_CHOICES, issueKeyLabel, isAllowed, useEffectiveAlgorithms } from '../../lib/policyAlgorithms'
import { RENEW_MAX_DAYS as MAX_DAYS } from '../../lib/renewalPrompt'
import { ISSUE_DEFAULT_LABELS, findAlgorithm, isPostQuantum, isUsable } from '../../lib/keyAlgorithms'
import { resolveDuplicateCa, resolveDuplicateTemplate } from '../../lib/duplicateCertificate'
import { cabfRefusalOf } from '../../lib/cabf'
import { keyLabel } from '../../lib/certificateDetail'
import { dropDraft, keepDraft, takeDraft } from './issue/issueDrafts'
import { csrReviewInfo } from './issue/describeRequest'
import { appliedKeyUsages } from './issue/appliedUsages'
import { AdvancedPanel } from './issue/AdvancedPanel'
import { FieldError, fieldHelpers } from './issue/fields'
import { IssueHint } from './issue/IssueHint'
import { IssueReview } from './issue/IssueReview'
import { KeyFields } from './issue/KeyFields'
import { SansField } from './issue/SansField'
import { ValidityField } from './issue/ValidityField'
import { issueErrors, issueRequest } from './issue/issueRequest'
import {
  COMMON_EKUS, DEFAULT_DAYS, EKU_DEFAULTS_BY_TYPE, EKU_NAME, OID_RE, P, SAN_LABEL, SAN_TYPES, SHOW_HIDDEN, SHOW_PINS, SUBJECT_KEYS,
  extOf, freshDraft, num, snapshot, templateDuration, templateSubject, templateType,
} from './issue/issueForm'

// The Configure and Review steps on the shared step bar: Configure, once done, goes back to it
export function Steps({ step, t, onBack }) {
  return (
    <StepBar steps={[{ id: 'configure', label: t(`${P}stepConfigure`) }, { id: 'review', label: t(`${P}stepReview`) }]}
      current={step - 1} onGo={onBack} label={t(`${P}stepsLabel`)} />
  )
}

/**
 * @param {object} p
 * @param {(body: object, info: { kind: string, csr?: string }) => Promise<object|void>} p.onSubmit
 *   resolves to { approval: policyName } when the request now waits for approval, { cancelled: true } when the
 *   operator stepped back; throws to show the server's refusal in the Review step
 * @param {(outcome: object|undefined) => void} [p.onSent]  once the request went out; without it the Review
 *   step tells an approval itself
 * @param {(step: number) => void} [p.onStepChange]
 * @param {() => HTMLElement|null} [p.reviewFocus]  what takes the focus in the Review step (default: its title)
 * @param {boolean} [p.canUseCsr]  whether the operator may hand in a CSR (write:csrs)
 * @param {boolean} [p.administrator]  no approval policy holds what an administrator asks
 * @param {(detail: object, file: object) => void} [p.onPrefillFile]  offers « Prefill from a file » (#474)
 */
export function IssueCertificateForm({
  cas = [], initialData, onSubmit, onSent, onCancel, t, onStepChange, reviewFocus,
  canUseCsr = false, administrator = false, casLoaded = true, onPrefillFile,
}) {
  const uid = useId().replace(/:/g, '')
  const id = (name) => `${uid}-${name}`
  // A duplicate keeps no draft: the issuance draft of the form stays the operator's own
  const duplicate = initialData?.duplicate || null
  const op = duplicate ? null : 'issue'
  const [initial] = useState(() => {
    const fresh = freshDraft(initialData)
    const saved = initialData ? null : takeDraft(op)
    return { fresh, saved }
  })
  const [d, setD] = useState(() => (initial.saved ? { ...initial.fresh, ...initial.saved } : initial.fresh))
  const [restored, setRestored] = useState(!!initial.saved)
  // What a duplicate could not carry over, said above the form
  const [dupNotes, setDupNotes] = useState(() => duplicate?.notes || [])
  const noteId = (n) => `${n.key}:${JSON.stringify(n.params || {})}`
  // A note's `labels` are i18n keys of its params, translated here
  const noteParams = (n) => (n.labels
    ? { ...n.params, ...Object.fromEntries(Object.entries(n.labels).map(([k, v]) => [k, t(v)])) } : n.params)
  const addDupNote = (n) => setDupNotes((all) => (all.some((x) => noteId(x) === noteId(n)) ? all : [...all, n]))
  const set = (patch) => setD((prev) => ({ ...prev, ...(typeof patch === 'function' ? patch(prev) : patch) }))
  const pristine = useRef(snapshot(initial.fresh))
  // A value the form fills by itself: an untouched form stays untouched (no draft kept for it)
  const setAuto = (patch) => setD((prev) => {
    const next = { ...prev, ...(typeof patch === 'function' ? patch(prev) : patch) }
    if (snapshot(prev) === pristine.current) pristine.current = snapshot(next)
    return next
  })
  const [step, setStep] = useState(1)
  const [errors, setErrors] = useState({})
  const [announce, setAnnounce] = useState('')
  const [request, setRequest] = useState(null)
  const [reviewing, setReviewing] = useState(false)
  const [submitError, setSubmitError] = useState('')
  const [approval, setApproval] = useState(null)
  // #269: a ref, not state: a fast second click lands before React re-renders
  const [issuing, setIssuing] = useState(false)
  const issuingRef = useRef(false)
  const sentRef = useRef(false)
  const dRef = useRef(d)
  dRef.current = d
  const reviewTitle = useRef(null)
  const firstField = useRef(null)
  const submitButton = useRef(null)
  const focusLater = (target) => setTimeout(() => (typeof target === 'string' ? document.getElementById(id(target)) : target?.current)?.focus())

  // Closed without issuing: the draft waits for the next opening of the same operation
  useEffect(() => () => {
    if (op && !sentRef.current && snapshot(dRef.current) !== pristine.current) keepDraft(op, dRef.current)
  }, [op])
  useEffect(() => { onStepChange?.(step) }, [step, onStepChange])

  const [templates, setTemplates] = useState([])
  const [templatesLoaded, setTemplatesLoaded] = useState(false)
  // The CA whose templates are listed: a duplicate's template is judged against its own CA's list
  const [templatesFor, setTemplatesFor] = useState(null)
  const [knownEkus, setKnownEkus] = useState([])
  useEffect(() => {
    let cancelled = false
    ekuService.getKnown()
      .then((resp) => { if (!cancelled) setKnownEkus(resp?.data?.ekus || resp?.ekus || []) })
      .catch(() => { /* the five common EKUs and a custom OID stay available */ })
    return () => { cancelled = true }
  }, [])
  // Templates of the CA (with their pins) once one is chosen; CA templates are created elsewhere
  useEffect(() => {
    let cancelled = false
    const load = d.ca_id ? templatesService.getForCA(d.ca_id) : templatesService.getAll()
    const settle = (list) => {
      if (cancelled) return
      setTemplates(Array.isArray(list) ? list.filter((tpl) => tpl.template_type !== 'ca') : [])
      setTemplatesLoaded(true)
      setTemplatesFor(d.ca_id)
    }
    // An unreadable list (403) is an empty one: what waits on the templates still settles
    Promise.resolve(load).then((res) => settle(res?.data || res || [])).catch(() => settle([]))
    return () => { cancelled = true }
  }, [d.ca_id])

  const offeredTemplates = useMemo(() => templates.filter((tpl) => tpl.is_active !== false), [templates])
  const hasPinned = templates.some((tpl) => tpl.is_pinned)
  const listedTemplates = useMemo(() => {
    const pinned = offeredTemplates.filter((tpl) => tpl.is_pinned)
    const list = d.ca_id && pinned.length && !d.showAllTemplates ? pinned : offeredTemplates
    // The chosen template stays listed when the pin filter would hide it
    const chosen = offeredTemplates.find((tpl) => String(tpl.id) === d.template)
    return chosen && !list.includes(chosen) ? [...list, chosen] : list
  }, [offeredTemplates, d.ca_id, d.showAllTemplates, d.template])
  const template = offeredTemplates.find((tpl) => String(tpl.id) === d.template) || null
  const ext = useMemo(() => extOf(template), [template])
  const templateSanTypes = Array.isArray(ext.san_types)
    ? ext.san_types.map((s) => String(s).toLowerCase()).filter((s) => SAN_TYPES.includes(s)) : []
  const enforcedSanTypes = template?.enforce_san_types && templateSanTypes.length ? templateSanTypes : null

  // Key types the policies of this CA and template allow (#397); the server enforces them regardless
  const { allowedKeyTypes, allowedDigests, fips, fipsKeys, mldsa, pqStandalone, defaultKeyType } = useEffectiveAlgorithms({
    caId: d.ca_id, templateId: d.template,
  })
  const pairLabels = useMemo(() => ISSUE_KEY_CHOICES
    .map(([type, size]) => issueKeyLabel(type, size))
    .filter((l) => isAllowed(allowedKeyTypes, l) && isUsable(findAlgorithm(l), { fips, fipsKeys, mldsa })),
  [allowedKeyTypes, fips, fipsKeys, mldsa])
  // A post-quantum key the policies refuse alone (pq_standalone) is offered in a hybrid pair only
  const singleLabels = useMemo(() => (pqStandalone ? pairLabels.filter((l) => !isPostQuantum(l)) : pairLabels),
    [pairLabels, pqStandalone])
  const noKeyAllowed = singleLabels.length === 0
  const hybridClassical = pairLabels.filter((l) => !isPostQuantum(l))
  const hybridPq = pairLabels.filter(isPostQuantum)
  const hybridAvailable = hybridClassical.length > 0 && hybridPq.length > 0
  // Each side keeps its choice while allowed, else the server default when it fits that side, else the first
  const pickHybrid = (current, allowed) => (allowed.includes(current) ? current
    : [defaultKeyType, ...ISSUE_DEFAULT_LABELS].find((l) => l && allowed.includes(l)) ?? allowed[0] ?? '')
  const hybridChoice = { classical: pickHybrid(d.hybrid_classical, hybridClassical), pq: pickHybrid(d.hybrid_pq, hybridPq) }
  const csrMode = canUseCsr && d.keySource === 'csr'
  const isHybrid = d.hybrid && hybridAvailable && !csrMode

  // The server's default key for this CA and template, until the user or a template picks one. Set, as the switch below,
  // before the form is drawn: a key shown is the key sent
  useLayoutEffect(() => {
    const label = defaultKeyType && findAlgorithm(defaultKeyType)?.issue ? defaultKeyType : ''
    setD((prev) => (prev.keyBy || prev.key === label ? prev : { ...prev, key: label }))
  }, [defaultKeyType])
  // A key the policies forbid switches to the server default, else one of its family, else the first allowed
  useLayoutEffect(() => {
    if (noKeyAllowed) return
    const cur = dRef.current
    if (duplicate?.key && cur.key === duplicate.key && !singleLabels.includes(cur.key)) {
      addDupNote({ key: 'certificates.duplicate.notes.keyReplaced', params: { key: keyLabel(cur.key, t) } })
    }
    setD((prev) => {
      if ((!prev.key && !allowedKeyTypes) || singleLabels.includes(prev.key)) return prev
      const family = findAlgorithm(prev.key)?.issue?.[0]
      const def = !prev.keyBy && singleLabels.includes(defaultKeyType) ? defaultKeyType : null
      const next = def || singleLabels.find((l) => findAlgorithm(l)?.issue?.[0] === family) || singleLabels[0]
      return next === prev.key ? prev : { ...prev, key: next }
    })
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [singleLabels, allowedKeyTypes, noKeyAllowed, defaultKeyType])

  const caLimit = (caId) => {
    const ca = cas.find((c) => String(c.id) === String(caId))
    const value = ca?.valid_to || ca?.expires || ca?.expiry
    // An authority without expiry sets no end to what it signs
    const expiry = typeof value === 'string' && !isNoExpiry(value) ? value.split('T')[0] : null
    const left = expiry ? daysRemaining(expiry) : null
    const max = Math.max(1, Math.min(MAX_DAYS, left ?? MAX_DAYS))
    return { ca, expiry, max, bound: left != null && left < MAX_DAYS }
  }
  const limit = caLimit(d.ca_id)
  const selectedCa = limit.ca
  // BR 6.1.1.3: a CA in the CA/Browser Forum mode never certifies a key UCM generates
  const cabfCa = !!selectedCa?.cabf_mode
  useEffect(() => {
    if (cabfCa && canUseCsr) set({ keySource: 'csr' })
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [cabfCa, selectedCa?.id])
  const caExpiry = limit.expiry
  const maxDays = limit.max
  // Offered under an issuing CA without expiry outside the CA/Browser Forum mode only (#497)
  const canNoExpiry = !!selectedCa?.no_expiry && !selectedCa?.cabf_mode
  const noExpiry = canNoExpiry && (d.no_expiry ?? !!template?.no_expiry)
  const today = useMemo(() => new Date().toISOString().split('T')[0], [])
  const defaultDays = template?.validity_days || DEFAULT_DAYS
  /** The template's duration (or the default), whole days brought within *max* days. */
  const fittedDefault = (tpl, max) => {
    const own = templateDuration(tpl)
    const seconds = durationSeconds(own)
    return seconds > max * DAY_SECONDS ? daysDuration(max) : own
  }
  const caLabel = (ca) => ca?.descr || ca?.common_name || ''

  const issuingCas = listedForIssuance(signingCas(cas), d.showHiddenCas, d.ca_id)
  const hiddenCount = hiddenFromIssuance(signingCas(cas), d.ca_id)
  const unlisted = unlistedSigningCas(cas)
  const signers = signingCas(cas)
  const caOption = caOptionLabeler(t, cas, issuingCas, caLabel)

  // A sole choice is made for the user; several wait for theirs (a draft or the opener may have made it)
  const soleCa = !restored && !duplicate && !d.ca_id && signers.length === 1 ? String(signers[0].id) : null
  useEffect(() => {
    if (!soleCa) return
    const { max } = caLimit(soleCa)
    setAuto((prev) => ({ ca_id: soleCa, ...(prev.daysBy || prev.validity_unit !== 'days' ? {} : { validity_days: String(Math.min(Number(prev.validity_days) || DEFAULT_DAYS, max)) }) }))
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [soleCa])
  const soleTemplate = !restored && !duplicate && templatesLoaded && !d.template && offeredTemplates.length === 1
    ? String(offeredTemplates[0].id) : null
  useEffect(() => {
    if (soleTemplate) applyTemplate(soleTemplate, { auto: true })
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [soleTemplate])

  // A duplicate's CA, then its template, once their lists are loaded: absent or unusable, left empty and said
  const [dupCaPending, setDupCaPending] = useState(!!duplicate)
  const [dupTplPending, setDupTplPending] = useState(!!duplicate)
  useEffect(() => {
    if (!dupCaPending || !casLoaded) return
    setDupCaPending(false)
    const { caId, note } = resolveDuplicateCa(duplicate, signers)
    if (note) addDupNote(note)
    if (caId) chooseCa(caId)
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [dupCaPending, casLoaded, cas])
  useEffect(() => {
    if (!dupTplPending || dupCaPending || !templatesLoaded || templatesFor !== d.ca_id) return
    setDupTplPending(false)
    const { template: tpl, note } = resolveDuplicateTemplate(duplicate, offeredTemplates)
    if (note) addDupNote(note)
    if (!tpl) return
    // The template's own extensions apply; the certificate's EKUs all stay, whatever the type implies
    const own = new Set((Array.isArray(tpl.custom_extensions) ? tpl.custom_extensions : []).map((x) => x?.oid))
    set((prev) => ({
      template: String(tpl.id), cert_type: templateType(tpl),
      extra_ekus: [...new Set([...(EKU_DEFAULTS_BY_TYPE[prev.cert_type] || []), ...prev.extra_ekus])],
      customExt: prev.customExt.filter((r) => !own.has(String(r.oid || '').trim())),
    }))
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [dupTplPending, dupCaPending, templatesLoaded, templatesFor, d.ca_id])

  // Values follow the template unless the user changed them and the new template still allows them
  const applyTemplate = (templateId, { auto = false } = {}) => {
    const tpl = templateId ? offeredTemplates.find((x) => String(x.id) === templateId) : null
    const tplKey = tpl?.key_type && findAlgorithm(tpl.key_type)?.issue ? tpl.key_type : null
    const prev = dRef.current
    const kept = []
    const reset = []
    const next = { template: templateId }
    if (prev.keyBy === 'user') { if (tplKey && tplKey !== prev.key) kept.push(t(`${P}keptKey`)) }
    else if (tplKey) Object.assign(next, { key: tplKey, keyBy: 'template' })
    // A keyless template releases only a template's key, never the user's own choice
    else if (prev.keyBy === 'template') Object.assign(next, { key: '', keyBy: null })
    const target = fittedDefault(tpl, maxDays)
    const typed = { amount: prev.validity_days, unit: prev.validity_unit || 'days' }
    if (prev.daysBy === 'user' && prev.validityMode === 'days') {
      if (!durationProblem(typed, { max: maxDays * DAY_SECONDS })) {
        if (durationSeconds(typed) !== durationSeconds(target)) kept.push(t(`${P}keptValidity`))
      } else { reset.push(t(`${P}keptValidity`)); Object.assign(next, { validity_days: target.amount, validity_unit: target.unit, daysBy: null }) }
    } else if (prev.validityMode === 'days') Object.assign(next, { validity_days: target.amount, validity_unit: target.unit })
    next.cert_type = templateType(tpl)
    // The previous template's subject leaves with it; what the user typed stays
    const before = templateSubject(offeredTemplates.find((x) => String(x.id) === prev.template))
    const subject = Object.fromEntries(SUBJECT_KEYS.map((k) => [k, before[k] && prev.subject[k] === before[k] ? '' : prev.subject[k]]))
    Object.assign(subject, templateSubject(tpl))
    next.subject = subject
    const allowed = tpl?.enforce_san_types ? (extOf(tpl).san_types || []).map((s) => String(s).toLowerCase()) : null
    const banned = allowed?.length ? [...new Set(prev.sans.filter((s) => s.value.trim() && !allowed.includes(s.type)).map((s) => SAN_LABEL[s.type]))] : []
    setErrors({})
    ;(auto ? setAuto : set)(next)
    if (auto) return
    setAnnounce(tpl ? [
      t(`${P}templateApplied`, { name: tpl.name }),
      kept.length ? t(`${P}templateKept`, { list: kept.join(', ') }) : '',
      reset.length ? t(`${P}templateReset`, { list: reset.join(', ') }) : '',
      banned.length ? t(`${P}templateBannedSans`, { types: banned.join(', ') }) : '',
    ].filter(Boolean).join(' ') : '')
  }

  // A chosen authority bounds the validity: untouched it follows, typed it shrinks and says so
  const chooseCa = (caId) => {
    clearError('ca')
    const bound = caLimit(caId)
    const prev = dRef.current
    const patch = { ca_id: caId }
    let note = ''
    if (prev.validityMode === 'days') {
      const typed = durationSeconds({ amount: prev.validity_days, unit: prev.validity_unit || 'days' })
      if (!prev.daysBy) {
        const fitted = fittedDefault(template, bound.max)
        Object.assign(patch, { validity_days: fitted.amount, validity_unit: fitted.unit })
      } else if (typed > bound.max * DAY_SECONDS) {
        Object.assign(patch, { validity_days: String(bound.max), validity_unit: 'days' })
        note = t(`${P}validityFitted`, { days: num(bound.max), ca: caLabel(bound.ca), date: formatDate(bound.expiry, { time: false }) })
      }
    }
    set(patch)
    setAnnounce(note)
  }

  // A template without the DNS type gives a one-label CN no DNS name, as the server
  const noDnsType = !!enforcedSanTypes && !enforcedSanTypes.includes('dns')
  const autoSans = useMemo(() => (csrMode ? [] : getAutoSansFromCn({
    cn: d.cn, certType: d.cert_type, subjectEmail: d.subject.email,
    sansGiven: noDnsType || d.sans.some((s) => s.value.trim()),
  })), [d.cn, d.cert_type, d.subject.email, d.sans, csrMode, noDnsType])
  const wildcardBase = useMemo(() => {
    const cn = d.cn.trim()
    if (!cn.startsWith('*.') || csrMode) return null
    const base = cn.slice(2)
    if (!base.includes('.') || d.sans.some((s) => s.type === 'dns' && s.value === base)) return null
    return base
  }, [d.cn, d.sans, csrMode])

  const defaultEkus = useMemo(() => {
    const names = ext.extended_key_usage
    if (template && Array.isArray(names) && names.length) {
      const byName = Object.fromEntries([...knownEkus.map((e) => [String(e.name).toLowerCase(), e.oid]),
        ...COMMON_EKUS.map(([n, oid]) => [n.toLowerCase(), oid])])
      return names.map((n) => (OID_RE.test(n) ? n : byName[String(n).toLowerCase()])).filter(Boolean)
    }
    return EKU_DEFAULTS_BY_TYPE[d.cert_type] || []
  }, [ext, template, knownEkus, d.cert_type])
  const ekuLabel = (oid) => (EKU_NAME[oid] ? t(`${P}eku.${EKU_NAME[oid]}`) : (knownEkus.find((e) => e.oid === oid)?.name || oid))

  const focusField = (key) => {
    const target = {
      cn: 'cn', ca: 'ca', csr: 'csr', days: d.validityMode === 'date' ? 'date' : 'days', key: 'key', keyUsage: 'ku-0',
    }[key] || (key.startsWith('san-') ? `san-value-${key.slice(4)}` : key.startsWith('extv-') ? `ext-value-${key.slice(5)}`
      : key.startsWith('ext-') ? `ext-oid-${key.slice(4)}` : null)
    // After the render that shows the field
    if (target) focusLater(target)
  }

  const toReview = async (event) => {
    event.preventDefault()
    if (reviewing) return
    const found = issueErrors({ t, d, caLabel, selectedCa, caExpiry, maxDays, bound: limit.bound, today, noExpiry, csrMode, noKeyAllowed, enforcedSanTypes, template, autoSans })
    setErrors(found)
    const keys = Object.keys(found)
    if (keys.length) {
      // Advanced unfolds for any error it holds, not only for the first one
      if (keys.some((k) => k.startsWith('ext-') || k.startsWith('extv-') || k === 'keyUsage')) set({ advanced: true })
      setAnnounce(t(`${P}fixErrors`, { count: keys.length }))
      focusField(keys[0])
      return
    }
    const next = issueRequest({ d, noExpiry, csrMode, autoSans, isHybrid, hybridChoice })
    if (next.kind === 'csr') {
      setReviewing(true)
      try {
        let decoded
        try {
          const res = await toolsService.decodeCsr({ pem: next.csr })
          decoded = res?.data || res || {}
        } catch (err) {
          throw new Error(t(`${P}csrUnreadable`, { message: err?.message || '' }))
        }
        // The names come from the server, by the signature's own rule; its refusal stays here
        const preview = await csrsService.previewSans(next.csr, next.body)
        next.csrInfo = csrReviewInfo(decoded, t, (preview?.data || preview || {}).sans)
      } catch (err) {
        setErrors({ csr: err?.message || t('common.operationFailed') })
        focusField('csr')
        return
      } finally {
        setReviewing(false)
      }
    }
    setAnnounce('')
    setSubmitError('')
    setRequest(next)
    setStep(2)
    setTimeout(() => (reviewFocus?.() || reviewTitle.current)?.focus())
  }

  const back = () => {
    setStep(1)
    setSubmitError('')
    focusLater(firstField)
  }

  const issue = async () => {
    if (issuingRef.current || !request) return
    issuingRef.current = true
    setIssuing(true)
    setSubmitError('')
    try {
      const outcome = await onSubmit(request.body, { kind: request.kind, csr: request.csr })
      if (outcome?.cancelled) return
      sentRef.current = true
      if (op) dropDraft(op)
      if (onSent) onSent(outcome)
      else if (outcome?.approval !== undefined) setApproval(outcome.approval || '')
    } catch (err) {
      // The refusal stays in the step; the entry is kept for a correction and Issue takes the focus back.
      // A refusal of the CA/Browser Forum mode lists its violations (#483)
      const refusal = cabfRefusalOf(err)
      setSubmitError(refusal ? { refusal } : (err?.message || t('common.operationFailed')))
      focusLater(submitButton)
    } finally {
      issuingRef.current = false
      setIssuing(false)
    }
  }

  const resetDraft = () => {
    if (op) dropDraft(op)
    setD(initial.fresh)
    pristine.current = snapshot(initial.fresh)
    setRestored(false)
    setErrors({})
    setAnnounce('')
    focusLater(firstField)
  }

  // --- Rendering -----------------------------------------------------------------------------
  const clearError = (...keys) => {
    if (keys.some((k) => errors[k])) setErrors((all) => Object.fromEntries(Object.entries(all).filter(([k]) => !keys.includes(k))))
  }
  const serverType = ['server', 'combined'].includes(d.cert_type)
  const { head, below, errorProps } = fieldHelpers(id, errors)
  const form = { id, t, d, set, errors, setErrors, clearError, focusLater }
  const hybrid = { available: hybridAvailable, on: isHybrid, classical: hybridClassical, pq: hybridPq, choice: hybridChoice }
  // What the certificate gets while no key usage is chosen: the template's or the type's, cut to what the key can do
  const appliedUsages = csrMode ? [] : appliedKeyUsages({
    templateUsages: ext.key_usage, certType: d.cert_type, family: findAlgorithm(isHybrid ? hybridChoice.classical : d.key)?.family,
    email: [...defaultEkus, ...d.extra_ekus].includes('1.3.6.1.5.5.7.3.4'),
  })
  const caHint = t(`${P}caCount`, { count: signers.length })
  const templateHint = template?.description || (template ? '' : t(`${P}templateNoneHint`))
  const cnHint = t(csrMode ? `${P}cnCsrHint` : serverType ? `${P}cnHint` : `${P}cnHintName`)
  const descriptionHint = t(csrMode ? `${P}descriptionCsrHint` : `${P}descriptionHint`)
  const renderConfigure = () => (
    <form onSubmit={toReview} noValidate>
      {onPrefillFile && <PrefillFromFile kind="certificate" onRead={onPrefillFile} />}
      {duplicate && (
        <div className="notice" role="note" data-testid="duplicate-note">
          <Icon name="help" />
          <span>
            {duplicate.file ? t('certificates.duplicate.fromFile', { file: duplicate.file }) : t('certificates.duplicate.todayRules')}
            {dupNotes.length > 0 && (
              <>
                {' '}{t('certificates.duplicate.notCopied')}
                <ul className="duplicate-notes">{dupNotes.map((n) => <li key={noteId(n)}>{t(n.key, noteParams(n))}</li>)}</ul>
              </>
            )}
          </span>
        </div>
      )}
      {restored && (
        <p className="notice draft-note" id="draft-note" data-testid="draft-note">
          <Icon name="help" />
          <span>{t(`${P}draftRestored`)} <button type="button" className="text-link" onClick={resetDraft}>{t(`${P}draftReset`)}</button></span>
        </p>
      )}
      <div id="issue-dynamic">
      <div className="form-layout">
        <div className="form-fields">
          <div className="field">
            {head('hint-template', t(`${P}template`), templateHint, <label htmlFor={id('template')}>{t(`${P}template`)}</label>)}
            <select id={id('template')} ref={firstField} data-autofocus="" value={d.template} aria-describedby={id('hint-template')}
              onChange={(e) => (e.target.value === SHOW_PINS
                ? set((prev) => ({ showAllTemplates: !prev.showAllTemplates })) : applyTemplate(e.target.value))}>
              <option value="">{t(`${P}noTemplate`)}</option>
              {listedTemplates.map((tpl) => <option key={tpl.id} value={String(tpl.id)}>{tpl.name}</option>)}
              {hasPinned && d.ca_id && (
                <option value={SHOW_PINS}>
                  {d.showAllTemplates ? t('templates.showPinnedOnly') : t('templates.showAllTemplates', { count: offeredTemplates.length })}
                </option>
              )}
            </select>
            {hintAsTip(templateHint) ? null : <small id={id('hint-template')}>{templateHint}</small>}
          </div>
          <div className="field">
            {head('hint-ca', t(`${P}authority`), caHint, <label htmlFor={id('ca')}>{t(`${P}authority`)}</label>)}
            <select id={id('ca')} value={d.ca_id} {...errorProps('ca', 'hint-ca')}
              onChange={(e) => (e.target.value === SHOW_HIDDEN
                ? set((prev) => ({ showHiddenCas: !prev.showHiddenCas })) : chooseCa(e.target.value))}>
              {!d.ca_id && <option value="">{t(`${P}selectCa`)}</option>}
              {issuingCas.map((ca) => <option key={ca.id} value={String(ca.id)}>{caOption(ca)}</option>)}
              {hiddenCount > 0 && (
                <option value={SHOW_HIDDEN}>{d.showHiddenCas ? t('cas.hideHiddenCas') : t('cas.showHiddenCas', { count: hiddenCount })}</option>
              )}
            </select>
            {below('hint-ca', caHint)}
            <FieldError id={id('err-ca')} message={errors.ca} />
          </div>

          <div className="field full">
            {head('hint-cn', dnLabel(t, 'commonName'), cnHint, <label htmlFor={id('cn')}>{dnLabel(t, 'commonName')}</label>)}
            <input id={id('cn')} value={d.cn} maxLength={253}
              disabled={csrMode} autoComplete="off" spellCheck="false"
              placeholder={csrMode ? '' : t(serverType ? `${P}cnHostPlaceholder` : `${P}cnNamePlaceholder`)}
              {...errorProps('cn', 'hint-cn')}
              onChange={(e) => { clearError('cn'); set({ cn: e.target.value }) }} />
            {below('hint-cn', cnHint)}
            <FieldError id={id('err-cn')} message={errors.cn} />
          </div>

          <div className="field full">
            {head('hint-description', t(`${P}description`), descriptionHint,
              <label htmlFor={id('description')}>{t(`${P}description`)} <span className="optional">{t(`${P}optional`)}</span></label>)}
            <input id={id('description')} value={d.description} maxLength={120} disabled={csrMode} autoComplete="off"
              placeholder={t(`${P}descriptionPlaceholder`)} aria-describedby={id('hint-description')}
              onChange={(e) => set({ description: e.target.value })} />
            {below('hint-description', descriptionHint)}
          </div>

          <KeyFields form={form} csrMode={csrMode} canUseCsr={canUseCsr} cabfCa={cabfCa} labels={singleLabels} noKeyAllowed={noKeyAllowed} hybrid={hybrid}
            template={template} defaultKeyType={defaultKeyType} />
          <ValidityField form={form} limit={limit} canNoExpiry={canNoExpiry} noExpiry={noExpiry} today={today} />

          <SansField form={form} autoSans={autoSans} wildcardBase={wildcardBase} enforcedSanTypes={enforcedSanTypes} csrMode={csrMode} serverType={serverType} />
          <AdvancedPanel form={form} template={template} csrMode={csrMode} defaultEkus={defaultEkus} knownEkus={knownEkus} ekuLabel={ekuLabel}
            appliedUsages={appliedUsages} hybrid={hybrid} />
        </div>
        <IssueHint id={id} t={t} template={template} signers={signers} caLabel={caLabel} unlisted={unlisted} singleLabels={singleLabels}
          pqPairOnly={pqStandalone && hybridPq.length > 0} defaultDays={defaultDays} enforcedSanTypes={enforcedSanTypes} templateSanTypes={templateSanTypes}
          canUseCsr={canUseCsr} allowedDigests={allowedDigests} defaultEkus={defaultEkus} ekuLabel={ekuLabel} />
      </div>
      </div>
      <p className="form-announce" role="status" aria-live="polite">{announce}</p>
      <div className="modal-actions">
        <button type="button" className="btn" onClick={onCancel}>{t('common.cancel')}</button>
        <button type="submit" className="btn primary" disabled={reviewing}>
          {t(`${P}toReview`)}<Icon name="right" />
        </button>
      </div>
    </form>
  )

  return (
    <>
      <Steps step={step} t={t} onBack={issuing ? undefined : back} />
      {step === 1 || !request ? renderConfigure() : (
        <IssueReview t={t} request={request} templates={offeredTemplates} template={template} cas={cas} ekuLabel={ekuLabel} defaultEkus={defaultEkus}
          appliedUsages={appliedUsages} approval={approval} submitError={submitError} issuing={issuing} onBack={back} onIssue={issue} onCancel={onCancel}
          titleRef={reviewTitle} submitRef={submitButton} administrator={administrator} />
      )}
    </>
  )
}
