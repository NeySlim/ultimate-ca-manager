/**
 * CAs Page — Create CA modal (self-contained with own state + effects)
 *
 * Props:
 *   open       — boolean, whether modal is open
 *   onClose    — called when modal should close
 *   cas        — array of existing CAs (for parent CA select dropdown)
 *   onSuccess  — called with the new CA after it is created
 *   initialData — a duplicate's prefill (lib/duplicateCertificate duplicateCA), read once on mount
 *   initialType, initialParentId — 'root' | 'intermediate' and its parent's id, read once on mount
 */
import { Fragment, cloneElement, isValidElement, useState, useEffect, useLayoutEffect, useMemo, useRef, useCallback } from 'react'
import { useTranslation } from 'react-i18next'
import { ApprovalSent } from '../../components/approvals/ApprovalSent'
import { heldBy } from '../../components/approvals/held'
import { AtelierDialog, Icon } from '../../components/atelier'
import { ValidityDaysHint } from '../../components/atelier/ValidityDaysHint'
import { HelpTip, WithTip } from '../../components/atelier/HelpTip'
import { RadioOption } from '../../components/atelier/Form'
import { hintAsTip } from '../../components/atelier/hintRule'
import { sectionHint } from '../../components/atelier/sectionHint'
import { validityHintId } from '../../lib/duration'
import { casService, hsmService } from '../../services'
import { useNotification } from '../../contexts'
import { useWebSocket } from '../../hooks'
import { extractData, downloadBlob } from '../../lib/utils'
import { dnLabel } from '../../lib/dnLabel'
import { signingCas, unlistedSigningCas, withLevels } from '../../lib/caSelection'
import { POLICY_DIGESTS, caKeyLabel, isAllowed, useEffectiveAlgorithms } from '../../lib/policyAlgorithms'
import { VALIDITY_YEAR_PRESETS, allowedCaKeys, caSchemeChoices, pastProfileHorizon as pastHorizon, rsaShortPastHorizon } from '../../lib/caKeyChoices'
import { PSS_HSM_TYPES } from '../../lib/signatureName'
import {
  CA_DEFAULT_LABELS, KEY_ALGORITHMS, algorithmForKeyType, algorithmName, defaultDigestFor, defaultKeyChoice, findAlgorithm,
  parentDigestFor, strongerDigest,
  groupedOptions, isBrainpool, isPostQuantum, isUntestedOn, isUsable, keyFamilyOptions, listAlgorithms,
} from '../../lib/keyAlgorithms'
import { COMPLIANCE_PROFILE_NAMES, limitsWithProfile, useComplianceDefault, useComplianceProfiles } from '../../lib/complianceProfiles'
import { duplicateCA, resolveDuplicateDigest, resolveDuplicateHsm, resolveDuplicateParent } from '../../lib/duplicateCertificate'
import { PrefillFromFile } from '../../components/PrefillFromFile'
import { HsmNoProviders, HsmProviderState } from '../../components/cas/HsmProviderState'
import { hsmConnected, hsmProviderLabel, initialHsmProviderId } from '../../lib/hsmProviders'
import { VALIDATION_TYPES, cabfRefusalOf } from '../../lib/cabf'
import { CATagField } from '../../components/cas/CATag'
import { tagsOf } from '../../lib/caTags'
import { CabfRefusal } from '../../components/cabf/CabfRefusal'
import { maxDurationSeconds } from '../../lib/expiry'

const CA_FAMILY_OPTIONS = keyFamilyOptions('ca')
const [DEFAULT_KEY_ALGO, DEFAULT_KEY_SIZE] = findAlgorithm(CA_DEFAULT_LABELS[0]).ca
const CUSTOM_VALIDITY = 'custom'
// Without expiry (#497): notAfter 99991231235959Z, a root or an intermediate under a parent without expiry
const NO_EXPIRY_VALIDITY = 'never'
// serverAuth and anyExtendedKeyUsage: a CA certificate with either may issue TLS server certificates
const TLS_EKUS = ['1.3.6.1.5.5.7.3.1', '2.5.29.37.0']

const ROOT_KEY_USAGE = ['keyCertSign', 'cRLSign']
const INTERMEDIATE_KEY_USAGE = ['digitalSignature', 'keyCertSign', 'cRLSign']
const CA_KU_OPTIONS = ['digitalSignature', 'keyCertSign', 'cRLSign']

// The policy settings a duplicate carries without a field of the form, by their RFC 5280 names
const CARRIED_NAMES = {
  inhibitAnyPolicy: 'inhibitAnyPolicy', policyConstraintsRequire: 'requireExplicitPolicy',
  policyConstraintsInhibit: 'inhibitPolicyMapping', siaUrls: 'SIA',
}

const NC_TYPE_OPTIONS = [
  { value: 'dns', labelKey: 'cas.nameConstraintTypeDns' },
  { value: 'ip', labelKey: 'cas.nameConstraintTypeIp' },
  { value: 'email', labelKey: 'cas.nameConstraintTypeEmail' },
]

/**
 * Repeatable {type, value} rows for a NameConstraints subtree list.
 * Mirrors the SAN editor in IssueCertificateForm.
 */
/** Consecutive options of one key group (groupedOptions) as one optgroup, the others as they are. */
function groupRuns(options) {
  const runs = []
  for (const o of options) {
    const last = runs[runs.length - 1]
    if (last && last.group === o.group) last.options.push(o)
    else runs.push({ group: o.group, options: [o] })
  }
  return runs
}

function NameConstraintRows({ id, label, hint, addLabel, rows, onChange }) {
  const { t } = useTranslation()
  const update = (idx, key, val) =>
    onChange(rows.map((r, i) => (i === idx ? { ...r, [key]: val } : r)))
  const add = () => onChange([...rows, { type: 'dns', value: '' }])
  const remove = (idx) => onChange(rows.filter((_, i) => i !== idx))

  // The mockup's SAN rows of the issue form: type, value, remove; then « Ajouter »
  const head = sectionHint({ id, legend: label, hint })
  return (
    <fieldset className="field full" {...head.props}>
      {head.legend}{head.intro}
      <div className="row-list">
        {rows.map((row, idx) => (
          <div key={idx} className="san-row">
            <label className="sr-only" htmlFor={`${id}-type-${idx}`}>{t('cas.create.constraintType', { n: idx + 1 })}</label>
            <select id={`${id}-type-${idx}`} value={row.type} onChange={(e) => update(idx, 'type', e.target.value)}>
              {NC_TYPE_OPTIONS.map((o) => <option key={o.value} value={o.value}>{t(o.labelKey)}</option>)}
            </select>
            <label className="sr-only" htmlFor={`${id}-value-${idx}`}>{t('cas.create.constraintValue', { n: idx + 1 })}</label>
            <input id={`${id}-value-${idx}`} placeholder={t('cas.nameConstraintValuePlaceholder')} value={row.value}
              autoComplete="off" spellCheck={false} onChange={(e) => update(idx, 'value', e.target.value)} />
            <button type="button" className="icon-btn" aria-label={t('common.remove')} onClick={() => remove(idx)}><Icon name="close" /></button>
          </div>
        ))}
      </div>
      <button type="button" className="btn quiet add-row" onClick={add}><Icon name="plus" />{addLabel}</button>
    </fieldset>
  )
}

export function CreateCAModal(props) {
  // « Prefill from a file » (#474): the file's prefill replaces the opener's and the form starts over from it
  const [fromFile, setFromFile] = useState(null)
  useEffect(() => { if (!props.open) setFromFile(null) }, [props.open])
  const prefillFile = useCallback((detail, file) => {
    setFromFile((prev) => ({ initialData: duplicateCA(detail, { file }).initialData, n: (prev?.n || 0) + 1 }))
  }, [])
  return <CreateCAForm key={fromFile?.n || 0} {...props} initialData={fromFile?.initialData || props.initialData || null}
    onPrefillFile={prefillFile} />
}

function CreateCAForm({ open, onClose, cas, onSuccess, initialData = null, initialType = null, initialParentId = null, onPrefillFile }) {
  const { t } = useTranslation()
  const { showSuccess, showError } = useNotification()
  const { muteToasts } = useWebSocket()

  // A duplicate (#474) seeds the form once; its parent is kept only while the picker offers it
  const dup = initialData?.duplicate ? initialData : null
  const [seed] = useState(() => {
    if (!dup) return null
    const parent = resolveDuplicateParent(dup.duplicate, cas)
    const parentKeyType = (cas || []).find((c) => String(c.id) === parent.parentId)?.key_type
    return {
      parentId: parent.parentId,
      digest: resolveDuplicateDigest(dup, parentKeyType),
      notes: [...(dup.duplicate.notes || []), ...(parent.note ? [parent.note] : [])],
    }
  })
  const [dupNotes, setDupNotes] = useState(() => seed?.notes || [])
  const noteId = (n) => `${n.key}:${JSON.stringify(n.params || {})}`
  const addDupNote = (n) => setDupNotes((all) => (all.some((x) => noteId(x) === noteId(n)) ? all : [...all, n]))
  const carried = dup?.carried || {}

  // The PKI setup assistant hands its type and parent over, read at the mount as a duplicate is
  const handed = !dup && ['root', 'intermediate'].includes(initialType) ? initialType : null
  const [createFormType, setCreateFormType] = useState(dup?.type || handed || 'root')
  const [createFormTag, setCreateFormTag] = useState(dup?.tag || '')
  const [createFormParentCAId, setCreateFormParentCAId] = useState(
    seed?.parentId ?? (handed === 'intermediate' && initialParentId != null ? String(initialParentId) : null))
  const [createFormKeyAlgo, setCreateFormKeyAlgo] = useState(dup?.key?.keyAlgo ?? DEFAULT_KEY_ALGO)
  const [createFormKeySize, setCreateFormKeySize] = useState(dup?.key?.keySize ?? DEFAULT_KEY_SIZE)
  const [createFormValidity, setCreateFormValidity] = useState(
    dup?.validity?.noExpiry ? NO_EXPIRY_VALIDITY
      : dup?.validity?.years ? String(dup.validity.years) : dup?.validity?.days ? CUSTOM_VALIDITY : '10')
  const [createFormValidityDays, setCreateFormValidityDays] = useState(dup?.validity?.days ? String(dup.validity.days) : '')
  const [showAdvanced, setShowAdvanced] = useState(!!dup)
  const [createFormPathLength, setCreateFormPathLength] = useState(dup?.pathLength ?? '')
  const [createFormNamedUrls, setCreateFormNamedUrls] = useState(!!dup?.namedUrls)
  const [createFormNCPermitted, setCreateFormNCPermitted] = useState(dup?.ncPermitted || [])
  const [createFormNCExcluded, setCreateFormNCExcluded] = useState(dup?.ncExcluded || [])
  const [createFormDigest, setCreateFormDigest] = useState(seed?.digest || 'auto')
  const [createFormSignatureScheme, setCreateFormSignatureScheme] = useState(dup?.signatureScheme || 'pkcs1v15')
  // null = untouched (the proposal applies), '' = no profile
  const [createFormProfile, setCreateFormProfile] = useState(dup ? (dup.complianceProfile ?? null) : null)
  // A source without KeyUsage takes the default of its type and key family
  const [createFormKeyUsage, setCreateFormKeyUsage] = useState(() => dup?.keyUsage
    || (dup && !(dup.type === 'root' && dup.key?.keyAlgo !== 'ML-DSA' && !/^ML-DSA/.test(dup.hsm?.algorithm || ''))
      ? INTERMEDIATE_KEY_USAGE : ROOT_KEY_USAGE))
  const [createFormEkuServerAuth, setCreateFormEkuServerAuth] = useState(!!dup?.ekuServerAuth)
  // A duplicate's other EKU OIDs, sent as they are beside the serverAuth box
  const [ekuKept, setEkuKept] = useState(dup?.ekuKept || [])
  const [showCertProfile, setShowCertProfile] = useState(!!dup)
  // #269: guard against double submits (slow RSA keygens invite double-clicks).
  // A ref, not state: state updates don't apply before React re-renders, so a
  // fast second click would slip through a state-closure guard.
  const [creating, setCreating] = useState(false)
  // The answer of a creation an approval policy holds: its screen replaces the form
  const [held, setHeld] = useState(null)
  // CA/Browser Forum mode (#483): asked for a root, inherited by a TLS subordinate of a CA in it
  const [createFormCabf, setCreateFormCabf] = useState(false)
  const [createFormCabfType, setCreateFormCabfType] = useState('dv')
  const [cabfRefusal, setCabfRefusal] = useState(null)
  const creatingRef = useRef(false)

  // HSM key storage state
  const [createFormKeyStorage, setCreateFormKeyStorage] = useState('local') // 'local' | 'hsm'
  const [createFormHsmProviderId, setCreateFormHsmProviderId] = useState('')
  const [createFormHsmKeyMode, setCreateFormHsmKeyMode] = useState('generate') // 'generate' | 'existing'
  const [createFormHsmKeyLabel, setCreateFormHsmKeyLabel] = useState('')
  const [createFormHsmKeyAlgorithm, setCreateFormHsmKeyAlgorithm] = useState(CA_DEFAULT_LABELS[0])
  const [createFormHsmKeyId, setCreateFormHsmKeyId] = useState('')
  const [hsmProviders, setHsmProviders] = useState([])
  const [hsmKeys, setHsmKeys] = useState([])
  const [hsmLoading, setHsmLoading] = useState(false)
  const [hsmLoaded, setHsmLoaded] = useState(false)
  // The server refused the HSM list (no read:hsm) or the creation on the chosen key (403, 409)
  const [hsmDenied, setHsmDenied] = useState(false)
  const [hsmRefusal, setHsmRefusal] = useState('')

  // Every provider is listed, its state beside it: one not connected says why rather than vanishing
  const loadHsmProviders = useCallback((isLive = () => true) => hsmService.getProviders()
    .then(res => {
      if (!isLive()) return
      const list = extractData(res) || []
      setHsmProviders(list)
      setCreateFormHsmProviderId((current) => current || initialHsmProviderId(list))
      setHsmDenied(false)
    })
    .catch((error) => {
      if (!isLive()) return
      setHsmProviders([])
      setHsmDenied(error?.status === 403)
    }), [])
  useEffect(() => {
    if (!open) return
    let cancelled = false
    setHsmLoading(true)
    loadHsmProviders(() => !cancelled)
      .finally(() => { if (!cancelled) { setHsmLoading(false); setHsmLoaded(true) } })
    return () => { cancelled = true }
  }, [open, loadHsmProviders])

  // A duplicate's HSM key is generated anew on the same provider while it is offered, else locally
  const hsmSeeded = useRef(false)
  const hsmFellBack = useRef(false)
  useEffect(() => {
    if (!dup?.hsm || !hsmLoaded || hsmSeeded.current) return
    hsmSeeded.current = true
    const res = resolveDuplicateHsm(dup.hsm, hsmProviders)
    if (!res.providerId) { hsmFellBack.current = true; addDupNote(res.note); return }
    setCreateFormKeyStorage('hsm')
    setCreateFormHsmProviderId(res.providerId)
    setCreateFormHsmKeyMode('generate')
    if (res.algorithm) setCreateFormHsmKeyAlgorithm(res.algorithm)
  }, [hsmLoaded]) // eslint-disable-line react-hooks/exhaustive-deps

  // A refusal belongs to the key that was tried
  useEffect(() => { setHsmRefusal('') },
    [createFormHsmKeyId, createFormHsmProviderId, createFormHsmKeyMode, createFormKeyStorage])

  // Reset form when modal closes
  useEffect(() => {
    if (open) return
    setCreateFormType('root')
    setCreateFormKeyAlgo(DEFAULT_KEY_ALGO)
    setCreateFormKeySize(DEFAULT_KEY_SIZE)
    setCreateFormDigest('auto')
    setCreateFormSignatureScheme('pkcs1v15')
    setCreateFormProfile(null)
    setCreateFormKeyUsage(ROOT_KEY_USAGE)
    setCreateFormEkuServerAuth(false)
    setEkuKept([])
    setShowCertProfile(false)
    setShowAdvanced(false)
    setCreateFormPathLength('')
    setCreateFormNamedUrls(false)
    setCreateFormNCPermitted([])
    setCreateFormNCExcluded([])
    setCreateFormValidity('10')
    setCreateFormValidityDays('')
  }, [open])

  // Reset HSM form state when modal closes
  useEffect(() => {
    if (open) return
    setCreateFormKeyStorage('local')
    setCreateFormHsmProviderId('')
    setCreateFormHsmKeyMode('generate')
    setCreateFormHsmKeyLabel('')
    setCreateFormHsmKeyAlgorithm(CA_DEFAULT_LABELS[0])
    setCreateFormHsmKeyId('')
  }, [open])

  // Policies of the parent CA, or the global ones for a root/external CA (#397)
  const policyLimits = useEffectiveAlgorithms({
    caId: createFormType === 'intermediate' ? createFormParentCAId : null,
    enabled: open,
  })

  // Compliance profile: proposed from the parent CA, else the global default
  const profiles = useComplianceProfiles({ enabled: open })
  const defaultProfile = useComplianceDefault({ enabled: open })
  const parentProfile = createFormType === 'intermediate'
    ? (cas || []).find(c => String(c.id) === String(createFormParentCAId))?.compliance_profile
    : null
  const proposedProfile = COMPLIANCE_PROFILE_NAMES.includes(parentProfile) ? parentProfile : defaultProfile
  const profileName = createFormProfile ?? proposedProfile
  const profile = profiles[profileName]
  const { allowedKeyTypes, allowedDigests, allowedSchemes, horizons, requireHsm, pqStandalone } =
    useMemo(() => limitsWithProfile(policyLimits, profile), [policyLimits, profile])
  // eu-acm: the CA key lives on an HSM
  const keyStorage = requireHsm ? 'hsm' : createFormKeyStorage

  // Apply RFC 5280 defaults when CA type changes. No EKU on any CA unless
  // asked for: a serverAuth-only issuing CA invalidates every clientAuth
  // leaf beneath it for OpenSSL-based validators (the v2.196 API default).
  // An ML-DSA root keeps digitalSignature, as the API gives it by default (RFC 9881).
  // The new CA's key: the local choice, the HSM key to generate, or the existing one picked
  const keyLabel = keyStorage === 'local'
    ? caKeyLabel(createFormKeyAlgo, createFormKeySize)
    : createFormHsmKeyMode === 'generate'
      ? createFormHsmKeyAlgorithm
      : hsmKeys.find(k => String(k.id) === createFormHsmKeyId)?.algorithm
  const keyRow = findAlgorithm(keyLabel)
  const mldsaKey = keyRow?.family === 'ML-DSA'
  // A duplicate's key usage and EKU stand until the type or the key family changes, even when the
  // source had no KeyUsage (idempotent under StrictMode)
  const kuFor = useRef(null)
  useLayoutEffect(() => {
    const now = `${createFormType}|${mldsaKey}`
    if (kuFor.current === null && dup) { kuFor.current = now; return }
    if (kuFor.current === now) return
    kuFor.current = now
    setCreateFormKeyUsage(createFormType === 'root' && !mldsaKey ? ROOT_KEY_USAGE : INTERMEDIATE_KEY_USAGE)
    setCreateFormEkuServerAuth(false)
    setEkuKept([])
  }, [createFormType, mldsaKey]) // eslint-disable-line react-hooks/exhaustive-deps
  const { fips, fipsKeys, mldsa } = policyLimits
  const allowedLocalKeys = useMemo(
    () => allowedCaKeys({ allowedKeyTypes, fips, fipsKeys, mldsa, pqStandalone }),
    [allowedKeyTypes, fips, fipsKeys, mldsa, pqStandalone],
  )
  const allowedDigestChoices = useMemo(
    () => POLICY_DIGESTS.filter(d => isAllowed(allowedDigests, d)), [allowedDigests])
  const noKeyAllowed = allowedLocalKeys.length === 0
  // The parent signs an intermediate: its key decides whether a digest applies (ML-DSA takes none)
  const parentKeyType = createFormType === 'intermediate'
    ? (cas || []).find(c => String(c.id) === String(createFormParentCAId))?.key_type
    : null
  const parentKeyRow = algorithmForKeyType(parentKeyType)
  // A key outside the registry (an HSM's RSA-8192) takes a digest
  const childHasDigest = keyRow?.digest !== null
  // A parent key outside the registry (RSA-8192) takes a digest, as on the server
  const keyHasDigest = parentKeyType ? parentKeyRow?.digest !== null : childHasDigest
  const noDigestAllowed = keyHasDigest && allowedDigestChoices.length === 0
  // 'auto' resolves like the server: the stronger of the child key's and the parent key's digests,
  // the parent's alone when the child takes none
  const childDigest = defaultDigestFor(createFormKeyAlgo, createFormKeySize)
  const parentDigest = parentDigestFor(parentKeyType)
  const suggested = childHasDigest ? strongerDigest(childDigest, parentDigest) : (parentDigest || childDigest)
  const autoDigest = allowedDigestChoices.includes(suggested) ? suggested : allowedDigestChoices[0]
  // A duplicate's digest is resolved again for each parent picked, against the form's current key,
  // until the operator picks a digest; a key outside the registry (keyRow undefined) falls back to the source's digest
  const digestPicked = useRef(false)
  useEffect(() => {
    if (dup && !digestPicked.current) setCreateFormDigest(resolveDuplicateDigest(dup, parentKeyType, keyRow?.digest))
  }, [parentKeyType]) // eslint-disable-line react-hooks/exhaustive-deps
  // Without expiry the horizons below are always passed: the days up to 9999
  const validityDaysValue = createFormValidity === NO_EXPIRY_VALIDITY ? Math.floor(maxDurationSeconds() / 86400) : createFormValidity === CUSTOM_VALIDITY
    ? parseInt(createFormValidityDays) : parseInt(createFormValidity) * 365
  // Load HSM signing keys when provider selected and "use existing" mode active
  useEffect(() => {
    if (keyStorage !== 'hsm' || createFormHsmKeyMode !== 'existing' || !createFormHsmProviderId) {
      setHsmKeys([])
      return
    }
    let cancelled = false
    hsmService.getSigningKeys({ providerId: parseInt(createFormHsmProviderId, 10), unused: true })
      .then(res => {
        if (cancelled) return
        setHsmKeys(extractData(res) || [])
      })
      .catch(() => { if (!cancelled) setHsmKeys([]) })
    return () => { cancelled = true }
  }, [keyStorage, createFormHsmKeyMode, createFormHsmProviderId])

  const horizonLabel = keyStorage === 'local'
    ? caKeyLabel(createFormKeyAlgo, createFormKeySize)
    : createFormHsmKeyMode === 'generate' ? createFormHsmKeyAlgorithm : null
  const rsa2048PastHorizon = createFormType !== 'external' && rsaShortPastHorizon(horizonLabel, validityDaysValue)
  const hsmProvider = hsmProviders.find(p => String(p.id) === createFormHsmProviderId)
  const hsmProviderType = hsmProvider?.provider_type
  // Brainpool only on a PKCS#11 provider; none shown until a provider is chosen. An HSM key
  // signs outside the loaded module: in FIPS mode only what every module approves (no fipsKeys)
  const hsmAlgorithms = useMemo(
    () => listAlgorithms({ generate: true, provider: hsmProviderType ?? '', fips, mldsa })
      .filter(a => isAllowed(allowedKeyTypes, a.label) && !(pqStandalone && isPostQuantum(a.label))),
    [allowedKeyTypes, hsmProviderType, fips, mldsa, pqStandalone])
  const hsmAlgorithmOptions = useMemo(() => hsmAlgorithms.map(a => a.label), [hsmAlgorithms])
  // Existing keys pass the same filters; one outside the registry (RSA-8192) is refused only in FIPS mode
  const usableHsmKeys = useMemo(() => hsmKeys.filter(k => {
    const row = findAlgorithm(k.algorithm)
    return isAllowed(allowedKeyTypes, k.algorithm) && (row ? isUsable(row, { fips, mldsa }) : !fips)
      && !(pqStandalone && isPostQuantum(k.algorithm))
  }), [hsmKeys, allowedKeyTypes, fips, mldsa, pqStandalone])
  // An HSM key synced from the token may be an RSA size the registry does not list ('RSA-8192')
  const keyIsRsa = keyRow?.family === 'RSA' || /^RSA-\d+$/.test(keyLabel ?? '')
  const pssAvailable = keyIsRsa && (keyStorage === 'local' || PSS_HSM_TYPES.includes(hsmProviderType))
  // The schemes the profile leaves: PSS imposed under bsi
  const schemeChoices = caSchemeChoices({ pssAvailable, allowedSchemes })
  const noSchemeAllowed = keyIsRsa && schemeChoices.length === 0
  const profileHorizon = createFormType !== 'external' ? horizons[horizonLabel] : null
  const pastProfileHorizon = pastHorizon(profileHorizon, validityDaysValue)
  // An intermediate is signed by a parent: without one the server refuses it
  const missingParent = createFormType === 'intermediate' && !createFormParentCAId
  const parentCa = createFormType === 'intermediate' && createFormParentCAId
    ? (cas || []).find((c) => String(c.id) === String(createFormParentCAId)) : null
  // No EKU, serverAuth or anyExtendedKeyUsage: the subordinate may issue TLS server certificates
  const tlsSubordinate = createFormEkuServerAuth || !ekuKept.length || ekuKept.some((o) => TLS_EKUS.includes(o))
  const cabfInherited = !!parentCa?.cabf_mode && tlsSubordinate
  const cabfOn = (createFormType === 'root' && createFormCabf) || cabfInherited
  const canNoExpiry = !cabfOn && (createFormType === 'root' || (createFormType === 'intermediate' && !!parentCa?.no_expiry))
  const noExpiry = canNoExpiry && createFormValidity === NO_EXPIRY_VALIDITY
  const policyBlocksCreate = noDigestAllowed || noSchemeAllowed || (keyStorage === 'local'
    ? noKeyAllowed
    : createFormHsmKeyMode === 'generate' && hsmAlgorithmOptions.length === 0)

  // A key or digest the policies forbid switches to the first allowed one, before the form is drawn: never shown and not sent
  const dupKeyRefused = useRef(false)
  useLayoutEffect(() => {
    if (noKeyAllowed) return
    if (allowedLocalKeys.some(([a, sz]) => a === createFormKeyAlgo && sz === createFormKeySize)) return
    if (dup?.key && dup.key.keyAlgo === createFormKeyAlgo && dup.key.keySize === createFormKeySize) dupKeyRefused.current = true
    const [algo, size] = allowedLocalKeys.find(([a]) => a === createFormKeyAlgo) || allowedLocalKeys[0]
    setCreateFormKeyAlgo(algo)
    setCreateFormKeySize(size)
  }, [allowedLocalKeys, noKeyAllowed, createFormKeyAlgo, createFormKeySize]) // eslint-disable-line react-hooks/exhaustive-deps
  // The duplicate's refused key is said once it is known to be local: its own, or an HSM one whose provider is gone
  useEffect(() => {
    if (!dupKeyRefused.current || keyStorage !== 'local' || (dup?.hsm && !hsmFellBack.current)) return
    addDupNote({ key: 'certificates.duplicate.notes.keyReplaced', params: { key: caKeyLabel(dup.key.keyAlgo, dup.key.keySize) } })
  }, [keyStorage, hsmLoaded, createFormKeyAlgo, createFormKeySize]) // eslint-disable-line react-hooks/exhaustive-deps
  useLayoutEffect(() => {
    if (createFormDigest !== 'auto' && !allowedDigestChoices.includes(createFormDigest)) {
      setCreateFormDigest('auto')
    }
  }, [allowedDigestChoices, createFormDigest])
  useLayoutEffect(() => {
    if (schemeChoices.length && !schemeChoices.includes(createFormSignatureScheme)) {
      setCreateFormSignatureScheme(schemeChoices[0])
    }
  }, [schemeChoices.join(), createFormSignatureScheme]) // eslint-disable-line react-hooks/exhaustive-deps
  useLayoutEffect(() => {
    if (hsmAlgorithmOptions.length && !hsmAlgorithmOptions.includes(createFormHsmKeyAlgorithm)) {
      // The duplicate's HSM algorithm the provider or the policies refuse: replaced, and said
      if (dup?.hsm?.algorithm && hsmSeeded.current && !hsmFellBack.current && createFormHsmKeyAlgorithm === dup.hsm.algorithm) {
        addDupNote({ key: 'cas.duplicate.notes.hsmAlgorithm', params: { key: dup.hsm.algorithm } })
      }
      setCreateFormHsmKeyAlgorithm(hsmAlgorithmOptions[0])
    }
  }, [hsmAlgorithmOptions, createFormHsmKeyAlgorithm]) // eslint-disable-line react-hooks/exhaustive-deps
  useLayoutEffect(() => {
    if (createFormHsmKeyId && !usableHsmKeys.some(k => String(k.id) === createFormHsmKeyId)) {
      setCreateFormHsmKeyId('')
    }
  }, [usableHsmKeys, createFormHsmKeyId])

  const handleCreateCA = async (e) => {
    e.preventDefault()
    if (creatingRef.current || missingParent) return
    creatingRef.current = true
    setCreating(true)
    try {
      const formData = new FormData(e.target)
      // NameConstraints: drop blank rows, trim values. External-CSR CAs get
      // their constraints from the signing CA, so never send them there.
      const cleanNC = (rows) =>
        rows
          .map((r) => ({ type: r.type, value: (r.value || '').trim() }))
          .filter((r) => r.value)
      const ncPermitted = createFormType === 'external' ? [] : cleanNC(createFormNCPermitted)
      const ncExcluded = createFormType === 'external' ? [] : cleanNC(createFormNCExcluded)
      const data = {
        commonName: formData.get('commonName'),
        organization: formData.get('organization'),
        organizationalUnit: formData.get('organizationalUnit'),
        country: formData.get('country'),
        state: formData.get('state'),
        locality: formData.get('locality'),
        description: formData.get('description'),
        ...(createFormTag.trim() && { tag: createFormTag.trim() }),
        keyAlgo: createFormKeyAlgo,
        // RSA bits and ML-DSA levels are numbers, curves are names
        keySize: /^\d+$/.test(createFormKeySize) ? parseInt(createFormKeySize, 10) : createFormKeySize,
        type: createFormType,
        // Validity and parent are decided by the external signer in external mode
        ...(createFormType !== 'external' && {
          // Chosen where it is refused (a parent that ends), the server says why
          ...(createFormValidity === NO_EXPIRY_VALIDITY ? { no_expiry: true } : createFormValidity === CUSTOM_VALIDITY
            ? { validityDays: parseInt(createFormValidityDays) }
            : { validityYears: parseInt(createFormValidity) }),
          parentCAId: createFormType === 'intermediate' ? createFormParentCAId : null,
        }),
        ...(createFormPathLength !== '' && { pathLength: parseInt(createFormPathLength) }),
        namedUrls: createFormNamedUrls,
        ...(keyHasDigest && { hashAlgorithm: createFormDigest }),
        ...(pssAvailable && { signatureScheme: createFormSignatureScheme }),
        ...(profileName ? { complianceProfile: profileName } : createFormProfile !== null && { complianceProfile: null }),
        keyUsage: createFormKeyUsage,
        ...(createFormType === 'intermediate' && {
          // Under a parent in the CA/Browser Forum mode a TLS subordinate carries serverAuth (BR 7.1.2.6)
          extendedKeyUsage: createFormEkuServerAuth || ekuKept.length || !cabfInherited
            ? [...(createFormEkuServerAuth ? ['serverAuth'] : []), ...ekuKept] : ['serverAuth'],
        }),
        ...(ncPermitted.length && { nameConstraintsPermitted: ncPermitted }),
        ...(ncExcluded.length && { nameConstraintsExcluded: ncExcluded }),
        // A duplicate's policy settings without a field here; an external signer sets its own
        ...(createFormType !== 'external' && carried),
        ...(createFormType === 'root' && createFormCabf && { cabfMode: true }),
        ...(cabfOn && { cabfValidationType: createFormCabfType }),
      }

      // HSM key storage — replaces local key fields
      if (keyStorage === 'hsm') {
        if (!createFormHsmProviderId) {
          showError(t('cas.create.hsmProviderRequired'))
          return
        }
        delete data.keyAlgo
        delete data.keySize
        if (createFormHsmKeyMode === 'generate') {
          const label = (createFormHsmKeyLabel || '').trim()
          if (!label) {
            showError(t('cas.create.hsmKeyLabelRequired'))
            return
          }
          if (!/^[a-zA-Z0-9_-]+$/.test(label)) {
            showError(t('cas.create.hsmKeyLabelInvalid'))
            return
          }
          data.hsmProviderId = parseInt(createFormHsmProviderId, 10)
          data.hsmKeyLabel = label
          data.hsmKeyAlgorithm = createFormHsmKeyAlgorithm
        } else {
          if (!createFormHsmKeyId) {
            showError(t('cas.create.hsmExistingKeyRequired'))
            return
          }
          data.hsmKeyId = parseInt(createFormHsmKeyId, 10)
        }
      }

      setHsmRefusal('')
      setCabfRefusal(null)
      muteToasts()
      const response = await casService.create(data)
      if (heldBy(response)) {
        setHeld({ ...heldBy(response), name: data.description || data.commonName })
        return
      }
      const created = extractData(response)
      if (created?.pending && created?.csr_pem) {
        // Hand the CSR to the user right away — it goes to the external CA.
        const name = created.descr || created.common_name || 'ca'
        downloadBlob(new Blob([created.csr_pem], { type: 'application/x-pem-file' }), `${name}.csr`)
        showSuccess(t('cas.csrDownloadStarted'))
      } else {
        showSuccess(t('messages.success.create.ca'))
      }
      onClose()
      onSuccess(created)
    } catch (error) {
      // A refusal of the mode lists its violations in the form, the entry kept for a correction
      const refusal = cabfRefusalOf(error)
      if (refusal) setCabfRefusal(refusal)
      else showError(error.message || t('cas.createFailed'))
      if (keyStorage === 'hsm' && (error?.status === 403 || error?.status === 409)) {
        setHsmRefusal(error.message || t('cas.createFailed'))
      }
    } finally {
      creatingRef.current = false
      setCreating(false)
    }
  }

  // A hint under its field when short, in the « ? » beside the label when long; the control is described by it either way
  const field = (id, label, control, hint) => {
    const tip = hintAsTip(hint?.text)
    const described = hint?.text && isValidElement(control) && control.type !== Fragment && !control.props['aria-describedby']
      ? cloneElement(control, { 'aria-describedby': `hint-${id}` }) : control
    return (
      <div className={hint?.full ? 'field full' : 'field'}>
        <WithTip tip={tip} id={`hint-${id}`} label={label} hint={hint?.text}><label htmlFor={id}>{label}</label></WithTip>
        {described}
        {hint?.text && !tip && <small id={`hint-${id}`}>{hint.text}</small>}
      </div>
    )
  }
  /** A check line whose hint follows its label: in the « ? » when long, under it when short or `mode` « inline ». */
  const checkHint = (id, label, hint, box, mode) => (
    <div className="field full">
      <WithTip tip={hintAsTip(hint, mode)} id={`hint-${id}`} label={label} hint={hint}><label className="checkbox-line">{box(`hint-${id}`)}<span>{label}</span></label></WithTip>
      {!hintAsTip(hint, mode) && <small id={`hint-${id}`}>{hint}</small>}
    </div>
  )
  const select = (id, value, onChange, options, extra = {}) => (
    <select id={id} value={value ?? ''} onChange={(e) => onChange(e.target.value)} {...extra}>
      {extra.required && !value && <option value="" disabled hidden>{t('cas.create.choose')}</option>}
      {groupRuns(options).map((run) => (run.group
        ? <optgroup key={run.group} label={run.group}>{run.options.map((x) => <option key={x.value} value={x.value}>{x.label}</option>)}</optgroup>
        : run.options.map((x) => <option key={x.value} value={x.value}>{x.label}</option>)))}
    </select>
  )
  const warn = (text, role = 'note') => <p className="notice warn" role={role}><Icon name="warning" /><span>{text}</span></p>
  const refuse = (text) => <p className="field-error" role="alert"><Icon name="warning" /><span>{text}</span></p>
  const radio = (name, value, current, onChange, label, { disabled = false, hint } = {}) => (
    <RadioOption id={`${name}-${value}`} name={name} option={{ value, label, hint }} checked={current === value} disabled={disabled} onPick={() => onChange(value)} />
  )
  /** A fold's toggle, then the « ? » of its introduction when long (a button cannot hold another). */
  const foldHead = (toggleEl, id, label, hint) => (hintAsTip(hint)
    ? <div className="advanced-head">{toggleEl}<HelpTip id={`hint-${id}`} label={label}>{hint}</HelpTip></div>
    : toggleEl)
  const toggle = (id, open, onToggle, label, sub) => (
    <button type="button" className="advanced-toggle" id={`${id}-toggle`} aria-expanded={open} aria-controls={id} onClick={onToggle}>
      <Icon name={open ? 'down' : 'right'} /><span>{label}</span>{sub && <small>{sub}</small>}
    </button>
  )
  const parentHint = unlistedSigningCas(cas) > 0 ? t('cas.notListedForSigning', { count: unlistedSigningCas(cas) }) : undefined
  const profileHint = createFormProfile === null && profileName
    ? t(COMPLIANCE_PROFILE_NAMES.includes(parentProfile) ? 'cas.complianceProfileFromParent' : 'cas.complianceProfileFromDefault')
    : t('cas.complianceProfileHelp')

  const subject = dup?.subject || {}
  const keptList = Object.entries(carried).map(([k, v]) => `${CARRIED_NAMES[k] || k} ${Array.isArray(v) ? v.join(' ') : v}`)
  if (createFormType === 'intermediate' && ekuKept.length) keptList.push(`extendedKeyUsage ${ekuKept.map((oid) => dup?.ekuNames?.[oid] || `(${oid})`).join(' ')}`)

  if (!open) return null
  if (held) {
    return (
      <AtelierDialog title={t('cas.create.title')} size="narrow" onClose={onClose} testId="create-ca-dialog">
        <ApprovalSent held={held} name={held.name} copy="ca" onClose={onClose} />
      </AtelierDialog>
    )
  }
  // The mockup's setupDialog(): a modal holding a form of `.form-fields`, then Annuler and the primary action
  return (
    <AtelierDialog title={t('cas.create.title')} onClose={onClose} testId="create-ca-dialog">
      <form id="create-ca-form" onSubmit={handleCreateCA}>
        <PrefillFromFile kind="ca" onRead={onPrefillFile} />
        {dup && (
          <div className="notice" role="note" data-testid="duplicate-ca-note">
            <Icon name="help" />
            <span>
              {dup.duplicate.file ? t('cas.duplicate.fromFile', { file: dup.duplicate.file }) : t('cas.duplicate.intro')} {t('cas.duplicate.cnWhy')}
              {dupNotes.length > 0 && (
                <>
                  {' '}{t('certificates.duplicate.notCopied')}
                  <ul className="duplicate-notes">{dupNotes.map((n) => <li key={noteId(n)}>{t(n.key, n.params)}</li>)}</ul>
                </>
              )}
              {keptList.length > 0 && createFormType !== 'external' && (
                <span className="duplicate-kept">{t('cas.duplicate.kept', { list: keptList.join(', ') })}</span>
              )}
            </span>
          </div>
        )}
        <div className="form-fields">
          {field('ca-type', t('common.type'), select('ca-type', createFormType, setCreateFormType, [
            { value: 'root', label: t('cas.rootCASelfSigned') },
            { value: 'intermediate', label: t('cas.intermediateCASigned') },
            { value: 'external', label: t('cas.externalCASigned') },
          ]), { text: createFormType === 'external' ? t('cas.create.externalHint') : undefined })}
          {createFormType === 'intermediate' && field('ca-parent', t('cas.parentCA'), select('ca-parent', createFormParentCAId, setCreateFormParentCAId,
            withLevels(t, cas, signingCas(cas), (c) => c.name || c.descr || c.common_name).map((ca) => ({ value: ca.id.toString(), label: ca.levelLabel })), { required: true, 'aria-describedby': parentHint ? 'hint-ca-parent' : undefined }),
          { text: parentHint })}

          <div className={dup ? 'field full duplicate-cn' : 'field full'}>
            <label htmlFor="ca-cn">{dnLabel(t, 'commonName')}</label>
            <input id="ca-cn" name="commonName" placeholder={t('cas.cnPlaceholder')} required maxLength={64} autoComplete="off"
              defaultValue={subject.cn || ''} {...(dup && { 'data-autofocus': '', 'aria-describedby': 'hint-ca-cn' })} />
            {dup && <small id="hint-ca-cn" className="warn">{t('cas.duplicate.cnHint')}</small>}
          </div>
          {field('ca-country', dnLabel(t, 'country'), <input id="ca-country" name="country" placeholder={t('common.countryPlaceholder')} maxLength={2} autoComplete="off" defaultValue={subject.country || ''} />)}
          {field('ca-state', dnLabel(t, 'state'), <input id="ca-state" name="state" placeholder={t('common.statePlaceholder')} autoComplete="off" defaultValue={subject.state || ''} />)}
          {field('ca-locality', dnLabel(t, 'locality'), <input id="ca-locality" name="locality" placeholder={t('cas.localityPlaceholder')} autoComplete="off" defaultValue={subject.locality || ''} />)}
          {field('ca-organization', dnLabel(t, 'organization'), <input id="ca-organization" name="organization" placeholder={t('cas.orgPlaceholder')} autoComplete="off" defaultValue={subject.organization || ''} />)}
          {field('ca-ou', dnLabel(t, 'orgUnit'), <input id="ca-ou" name="organizationalUnit" placeholder={t('csrs.departmentPlaceholder')} autoComplete="off" defaultValue={subject.organizational_unit || ''} />)}
          {field('ca-description', t('cas.label.displayName'), <input id="ca-description" name="description" placeholder={t('cas.label.displayNamePlaceholder')} maxLength={255} autoComplete="off" />)}
          <CATagField id="ca-tag" value={createFormTag} onChange={setCreateFormTag} tags={tagsOf(cas)} />

          {field('ca-profile', t('cas.complianceProfile'), select('ca-profile', profileName, (v) => setCreateFormProfile(v), [
            { value: '', label: t('cas.complianceProfileNone') },
            ...COMPLIANCE_PROFILE_NAMES.map((n) => ({ value: n, label: profiles[n] ? `${profiles[n].title} (${profiles[n].reference})` : n })),
          ], { 'aria-describedby': 'hint-ca-profile' }), { full: true, text: profileHint })}
          {requireHsm && warn(t('cas.create.profileRequiresHsm'))}

          {createFormType === 'root' && checkHint('ca-cabf', t('cas.cabf.createRoot'), t('cas.cabf.createRootHint'), (described) => (
            <input type="checkbox" checked={createFormCabf} onChange={(e) => setCreateFormCabf(e.target.checked)} data-testid="ca-cabf" aria-describedby={described} />
          ))}
          {cabfInherited && (
            <p className="notice" role="note" data-testid="cabf-inherited">
              <Icon name="shield" /><span>{t('cas.cabf.inherited', { name: parentCa.name || parentCa.descr || parentCa.common_name || '' })}</span>
            </p>
          )}
          {!!parentCa?.cabf_mode && !tlsSubordinate && (
            <p className="notice" role="note" data-testid="cabf-out-of-scope">
              <Icon name="help" /><span>{t('cas.cabf.outOfScope', { name: parentCa.name || parentCa.descr || parentCa.common_name || '' })}</span>
            </p>
          )}
          {cabfOn && field('ca-cabf-type', t('cas.cabf.validationType'), select('ca-cabf-type', createFormCabfType, setCreateFormCabfType,
            VALIDATION_TYPES.map((v) => ({ value: v, label: t(`templates.validation.types.${v}`) })),
            { 'aria-describedby': 'hint-ca-cabf-type' }), { full: true, text: t('cas.cabf.validationTypeHint') })}

          <fieldset className="field full">
            <legend>{t('cas.create.keyStorage')}</legend>
            <div className="choice-grid">
              {radio('keyStorage', 'local', keyStorage, setCreateFormKeyStorage, t('cas.create.keyStorageLocal'), { disabled: requireHsm })}
              {radio('keyStorage', 'hsm', keyStorage, setCreateFormKeyStorage, t('cas.create.keyStorageHsm'), { disabled: hsmDenied })}
            </div>
            {hsmDenied && <small>{t('cas.create.hsmNeedsRead')}</small>}
          </fieldset>

          {keyStorage === 'local' && (
            <>
              {field('ca-key-algo', t('common.keyAlgorithm'), select('ca-key-algo', createFormKeyAlgo, (value) => {
                setCreateFormKeyAlgo(value)
                const sizes = allowedLocalKeys.filter(([a]) => a === value).map(([, sz]) => sz)
                const preferred = defaultKeyChoice('ca', value, CA_DEFAULT_LABELS)?.[1]
                setCreateFormKeySize(sizes.includes(preferred) ? preferred : sizes[0] || preferred)
              }, CA_FAMILY_OPTIONS.filter((o) => noKeyAllowed || allowedLocalKeys.some(([a]) => a === o.value))))}
              {field('ca-key-size', t('common.keySize'), select('ca-key-size', createFormKeySize, (value) => setCreateFormKeySize(value),
                groupedOptions(
                  KEY_ALGORITHMS.filter((k) => k.ca && k.ca[0] === createFormKeyAlgo), t,
                  (k) => algorithmName(k, t, 'sizeKey'), (k) => k.ca[1],
                ).filter((o) => noKeyAllowed || allowedLocalKeys.some(([a, sz]) => a === createFormKeyAlgo && sz === o.value))))}
              {keyHasDigest && field('ca-digest', t('common.signatureAlgorithm'), select('ca-digest', createFormDigest, (value) => { digestPicked.current = true; setCreateFormDigest(value) }, [
                ...(noDigestAllowed ? [] : [{ value: 'auto', label: t('cas.create.digestAuto') }]),
                ...allowedDigestChoices.map((d) => ({ value: d, label: d.toUpperCase().replace('SHA', 'SHA-') })),
              ]), { text: createFormDigest === 'auto' && autoDigest ? t('cas.create.digestAutoHint', { digest: autoDigest.toUpperCase() }) : undefined })}
              {noKeyAllowed && refuse(t('cas.create.noKeyTypeAllowedByPolicy'))}
            </>
          )}
          {noSchemeAllowed && refuse(t('cas.create.noSchemeAllowedByProfile'))}
          {noDigestAllowed && refuse(t('cas.create.noDigestAllowedByPolicy'))}
          {createFormType !== 'external' && isBrainpool(horizonLabel) && warn(t('common.keyGroups.brainpoolWarning'))}
          {pastProfileHorizon && warn(t('cas.create.profileHorizon', { key: horizonLabel, date: profileHorizon }), undefined)}
          {rsa2048PastHorizon && warn(t('cas.create.rsa2048Horizon'), undefined)}

          {keyStorage === 'hsm' && (
            !hsmLoading && hsmProviders.length === 0 ? <HsmNoProviders /> : (
              <>
                {field('ca-hsm-provider', t('cas.create.hsmProvider'), select('ca-hsm-provider', createFormHsmProviderId,
                  (v) => { setCreateFormHsmProviderId(v); setCreateFormHsmKeyId('') },
                  hsmProviders.map((p) => ({ value: p.id.toString(), label: hsmProviderLabel(p, t) })), { required: true }))}
                <HsmProviderState provider={hsmProvider} onTested={loadHsmProviders} selectId="ca-hsm-provider" />
                <fieldset className="field">
                  <legend>{t('cas.create.hsmKeyMode')}</legend>
                  <div className="choice-grid">
                    {radio('hsmKeyMode', 'generate', createFormHsmKeyMode, setCreateFormHsmKeyMode, t('cas.create.hsmKeyModeGenerate'))}
                    {radio('hsmKeyMode', 'existing', createFormHsmKeyMode, setCreateFormHsmKeyMode, t('cas.create.hsmKeyModeExisting'))}
                  </div>
                </fieldset>
                {createFormHsmKeyMode === 'generate' && (
                  <>
                    {field('ca-hsm-label', t('cas.create.hsmKeyLabel'), <input id="ca-hsm-label" value={createFormHsmKeyLabel} required placeholder="ca-signing-key-1"
                      aria-describedby="hint-ca-hsm-label" onChange={(e) => setCreateFormHsmKeyLabel(e.target.value)} />, { text: t('cas.create.hsmKeyLabelHelp') })}
                    {field('ca-hsm-algo', t('cas.create.hsmKeyAlgorithm'), select('ca-hsm-algo', createFormHsmKeyAlgorithm, (v) => setCreateFormHsmKeyAlgorithm(v),
                      groupedOptions(hsmAlgorithms, t, (a) => a.label)))}
                    {isUntestedOn(createFormHsmKeyAlgorithm, hsmProviderType) && warn(t('hsm.mldsaUntestedGoogleKms'))}
                    {hsmAlgorithmOptions.length === 0 && refuse(t('cas.create.noKeyTypeAllowedByPolicy'))}
                  </>
                )}
                {createFormHsmKeyMode === 'existing' && (
                  createFormHsmProviderId && usableHsmKeys.length === 0 ? warn(t('cas.create.hsmNoUnusedKeys'), undefined)
                    : field('ca-hsm-key', t('cas.create.hsmExistingKey'), select('ca-hsm-key', createFormHsmKeyId, (v) => setCreateFormHsmKeyId(v),
                      usableHsmKeys.map((k) => ({ value: k.id.toString(), label: `${k.label} (${k.algorithm})` })), { required: true }))
                )}
              </>
            )
          )}
          {keyStorage === 'hsm' && hsmRefusal && refuse(hsmRefusal)}

          {keyIsRsa && field('ca-scheme', t('cas.signatureScheme'), select('ca-scheme', createFormSignatureScheme, (value) => setCreateFormSignatureScheme(value),
            schemeChoices.map((v) => ({ value: v, label: t(v === 'pss' ? 'cas.signatureSchemePss' : 'cas.signatureSchemePkcs1v15') })),
            { 'aria-describedby': 'hint-ca-scheme' }), { text: pssAvailable ? t('cas.signatureSchemeHelp') : t('cas.signatureSchemeHsmUnsupported') })}

          {createFormType !== 'external' && (
            <>
              {field('ca-validity', t('common.validityPeriod'), select('ca-validity', createFormValidity, (value) => setCreateFormValidity(value), [
                ...VALIDITY_YEAR_PRESETS.map((years) => ({ value: String(years), label: t('cas.yearsValidity', { count: years }) })),
                { value: CUSTOM_VALIDITY, label: t('cas.customValidityDays') },
                ...(canNoExpiry || createFormValidity === NO_EXPIRY_VALIDITY ? [{ value: NO_EXPIRY_VALIDITY, label: t('common.noExpiryOption') }] : []),
              ]), noExpiry ? { text: t('cas.noExpiryHelp') } : createFormValidity === NO_EXPIRY_VALIDITY ? { text: t('cas.noExpiryRefused') } : undefined)}
              {createFormValidity === CUSTOM_VALIDITY && field('ca-validity-days', t('cas.validityDays'),
                <>
                  <input id="ca-validity-days" name="validityDays" type="number" min={1} required value={createFormValidityDays}
                    aria-describedby={['hint-ca-validity-days', validityHintId(createFormValidityDays, 'approx-ca-validity-days')].filter(Boolean).join(' ')} onChange={(e) => setCreateFormValidityDays(e.target.value)} />
                  <ValidityDaysHint id="approx-ca-validity-days" days={createFormValidityDays} />
                </>,
                { text: t('cas.validityDaysHelpEnd') })}
            </>
          )}

          {/* Certificate profile (RFC 5280 Key Usage / EKU), folded as the issue form's « Avancé » */}
          <div className="field full advanced">
            {foldHead(toggle('ca-cert-profile', showCertProfile, () => setShowCertProfile(!showCertProfile), t('cas.create.certificateProfile')),
              'ca-cert-profile', t('cas.create.certificateProfile'), t('cas.create.certificateProfileHelp'))}
            <div className="advanced-panel" id="ca-cert-profile" hidden={!showCertProfile}>
              {showCertProfile && (
                <>
                  {!hintAsTip(t('cas.create.certificateProfileHelp')) && <p className="field full small muted">{t('cas.create.certificateProfileHelp')}</p>}
                  <fieldset className="field full eku-list">
                    <legend>{t('common.keyUsage')}</legend>
                    {CA_KU_OPTIONS.map((ku) => (
                      <label key={ku} className="checkbox-line">
                        <input type="checkbox" checked={createFormKeyUsage.includes(ku)} onChange={(e) => {
                          setCreateFormKeyUsage((prev) => (e.target.checked ? (prev.includes(ku) ? prev : [...prev, ku]) : prev.filter((x) => x !== ku)))
                        }} />
                        {ku}
                      </label>
                    ))}
                  </fieldset>
                  {createFormType === 'intermediate' && (
                    <label className="checkbox-line field full">
                      <input type="checkbox" checked={createFormEkuServerAuth} onChange={(e) => setCreateFormEkuServerAuth(e.target.checked)} />
                      {t('cas.create.ekuServerAuth')}
                    </label>
                  )}
                </>
              )}
            </div>
          </div>

          {/* Advanced constraints (RFC 5280) */}
          <div className="field full advanced">
            {toggle('ca-constraints', showAdvanced, () => setShowAdvanced(!showAdvanced), t('cas.advancedConstraints'))}
            <div className="advanced-panel" id="ca-constraints" hidden={!showAdvanced}>
              {showAdvanced && (
                <>
                  {field('ca-pathlen', t('cas.pathLength'), <input id="ca-pathlen" type="number" min="0" value={createFormPathLength}
                    placeholder={t('cas.pathLengthPlaceholder')} onChange={(e) => setCreateFormPathLength(e.target.value)} />)}
                  {createFormType === 'external' ? (
                    <p className="field full small muted">{t('cas.nameConstraintsExternalNote')}</p>
                  ) : (
                    <>
                      <NameConstraintRows id="nc-permitted" label={t('cas.nameConstraintsPermitted')} hint={t('cas.nameConstraintsPermittedHint')}
                        addLabel={t('cas.nameConstraintAddPermitted')} rows={createFormNCPermitted} onChange={setCreateFormNCPermitted} />
                      <NameConstraintRows id="nc-excluded" label={t('cas.nameConstraintsExcluded')} hint={t('cas.nameConstraintsExcludedHint')}
                        addLabel={t('cas.nameConstraintAddExcluded')} rows={createFormNCExcluded} onChange={setCreateFormNCExcluded} />
                    </>
                  )}
                  {/* It cannot be undone once enabled: that stays in view */}
                  {checkHint('ca-named-urls', t('cas.namedUrls'), t('cas.namedUrlsHint'), (described) => (
                    <input type="checkbox" checked={createFormNamedUrls} onChange={(e) => setCreateFormNamedUrls(e.target.checked)} aria-describedby={described} />
                  ), 'inline')}
                </>
              )}
            </div>
          </div>
        </div>
        {cabfRefusal && <CabfRefusal refusal={cabfRefusal} t={t} />}
        <div className="modal-actions">
          <button type="button" className="btn" onClick={onClose}>{t('common.cancel')}</button>
          <button type="submit" className="btn primary" data-write=""
            disabled={
              creating || policyBlocksCreate || missingParent || (
                keyStorage === 'hsm' && (
                  hsmProviders.length === 0
                  // Nothing is created on a provider that is not connected
                  || (!!hsmProvider && !hsmConnected(hsmProvider))
                  || (createFormHsmKeyMode === 'existing' && !!createFormHsmProviderId && usableHsmKeys.length === 0)
                )
              )
            }>
            {creating ? t('common.creating') : t('common.createCA')}
          </button>
        </div>
      </form>
    </AtelierDialog>
  )
}
