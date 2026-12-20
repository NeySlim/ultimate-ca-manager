/**
 * The ACME proxy set up in one dialog of four steps (DNS provider, domains, upstream account, clients).
 * Each step saves what it creates when Suivant is pressed, with the routes the other views use, so
 * closing keeps it and a reopening picks it up (`resume`, held by the page). A failed test offers
 * Corriger or Continuer quand même; any other refusal stays in its step.
 */
import { useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { AtelierDialog } from '../../components/atelier/AtelierDialog'
import { Steps } from '../../components/atelier/Steps'
import { Btn, IconBtn } from '../../components/atelier/Btn'
import { ChoiceField, Input, Notice, Select, Textarea } from '../../components/atelier/Form'
import { acmeService } from '../../services'
import { isConnectionTestFailure, testFailureReason } from '../../services/connectionTest'
import { useNotification } from '../../contexts'
import { useClipboard } from '../../hooks'
import { publicBaseUrl } from '../../lib/utils'
import { DnsProviderFields } from './DnsProviderForm'
import { dnsProviderProblem, emptyDnsProvider } from './dnsProviderEntry'
import { ACME_CA_PRESETS, DEFAULT_CA_PRESET, caPreset, presetDirectoryUrl } from './caPresets'
import { NO_TXT_TYPES, SINGLE_TXT_VALUE_TYPES, bareZone, contactEmailProblem, normalizeZones, proxyActivation, proxyDirectoryUrl, slugifyLabel, uniqueLabel } from './proxySetup'
import { PROXY_SNIPPET_IDS, buildProxySnippets } from './proxySnippets'

const P = 'acme.proxyWizard.'
const LAST = 3
const SNIPPET_LABELS = { certbot: 'certbot', acmesh: 'acme.sh', traefik: 'Traefik' }
const SLUG_TRIES = 20

const hostOf = (url) => { try { return new URL(url).hostname } catch { return '' } }
const sameId = (a, b) => a != null && b != null && Number(a) === Number(b)
const dataOf = (res) => res?.data ?? res

// The slug a retry asks for: the server's own, suffixed, within its 63 characters
const suffixedSlug = (label, n) => `${slugifyLabel(label).slice(0, 63 - String(n).length - 1).replace(/-+$/, '')}-${n}`

export default function ProxySetupWizard({
  dnsProviders = [], dnsProviderTypes = [], acmeDomains = [], caAccounts = [], clientSettings = {}, eabRequired = false,
  resume = {}, onResume, onClose, onFinish, onOpenEab, canDelete = false,
}) {
  const { t } = useTranslation()
  const { showSuccess, showConfirm } = useNotification()
  const { copy } = useClipboard()

  // What the wizard created joins the lists the page gave, until the page reads them again at the close
  const [providers, setProviders] = useState(dnsProviders)
  const [domains, setDomains] = useState(acmeDomains)
  const [accounts, setAccounts] = useState(caAccounts)
  const [settings, setSettings] = useState(clientSettings)

  const usableProviders = providers.filter((p) => !NO_TXT_TYPES.includes(p.provider_type))
  const providerTypes = dnsProviderTypes.filter((pt) => !NO_TXT_TYPES.includes(pt.type))
  const firstProvider = () => {
    const kept = usableProviders.find((p) => sameId(p.id, resume.providerId))
    return (kept || usableProviders.find((p) => p.is_default) || usableProviders[0])?.id ?? null
  }
  const firstAccount = () => {
    const kept = accounts.find((a) => sameId(a.id, resume.accountId))
    const holder = accounts.find((a) => sameId(a.id, settings.proxy_acme_account_id))
    return (kept || holder || accounts.find((a) => a.is_default) || accounts[0])?.id ?? null
  }

  const [providerId, setProviderId] = useState(firstProvider)
  const [accountId, setAccountId] = useState(firstAccount)
  const [step, setStep] = useState(() => {
    let s = Math.min(Math.max(Number(resume.step) || 0, 0), LAST)
    if (s >= 1 && providerId == null) s = 0
    if (s >= LAST && accountId == null) s = 2
    return s
  })
  const [busy, setBusy] = useState(false)
  const busyRef = useRef(false)
  const [error, setError] = useState('')
  const [carried, setCarried] = useState([])

  // Step 1: DNS provider
  const [dnsMode, setDnsMode] = useState(usableProviders.length ? 'existing' : 'new')
  const [dnsForm, setDnsForm] = useState(() => emptyDnsProvider(null, ''))
  const [createdProviderId, setCreatedProviderId] = useState(null)
  const [dnsVerdict, setDnsVerdict] = useState(null)

  // Step 2: domains
  const provider = providers.find((p) => sameId(p.id, providerId))
  const singleTxt = SINGLE_TXT_VALUE_TYPES.includes(provider?.provider_type)
  const [zonesText, setZonesText] = useState('')
  const [wildcard, setWildcard] = useState(!singleTxt)
  const [zoneVerdict, setZoneVerdict] = useState(null)
  useEffect(() => { setWildcard(!singleTxt) }, [singleTxt])

  // Step 3: upstream account
  const [acctMode, setAcctMode] = useState(accounts.length ? 'existing' : 'new')
  const [presetId, setPresetId] = useState(DEFAULT_CA_PRESET)
  const preset = caPreset(presetId)
  const [token, setToken] = useState('')
  const [customUrl, setCustomUrl] = useState('')
  const [email, setEmail] = useState(clientSettings.email || '')
  const [label, setLabel] = useState(() => uniqueLabel(caPreset(DEFAULT_CA_PRESET).name, caAccounts.map((a) => a.label)))
  const [labelTouched, setLabelTouched] = useState(false)
  const [eabKid, setEabKid] = useState('')
  const [eabHmac, setEabHmac] = useState('')
  const [tosAccepted, setTosAccepted] = useState(false)
  const [probe, setProbe] = useState(null)
  const probeSeq = useRef(0)
  const [createdAccount, setCreatedAccount] = useState(null)
  const [abandoned, setAbandoned] = useState([])

  // Step 4: clients
  const [snippetId, setSnippetId] = useState(PROXY_SNIPPET_IDS[0])

  const titleRef = useRef(null)
  const mounted = useRef(false)
  useEffect(() => {
    if (mounted.current) titleRef.current?.focus()
    mounted.current = true
  }, [step])
  const problemRef = useRef(null)
  useEffect(() => {
    const box = problemRef.current
    if (!box) return
    box.scrollIntoView?.({ block: 'nearest' })
    box.focus({ preventScroll: true })
  }, [error, dnsVerdict, zoneVerdict])

  const run = async (work) => {
    if (busyRef.current) return
    busyRef.current = true
    setBusy(true)
    setError('')
    try {
      await work()
    } catch (e) {
      setError(e?.message || t('messages.errors.saveFailed.generic'))
    } finally {
      busyRef.current = false
      setBusy(false)
    }
  }

  const goTo = (next, notes = []) => {
    setError('')
    setCarried(notes)
    setDnsVerdict(null)
    setZoneVerdict(null)
    setStep(next)
    onResume?.({ step: next })
  }

  // A call in flight keeps the dialog open: closing then would leave its answer nowhere
  const requestClose = () => { if (!busyRef.current) onClose?.() }

  // ── Step 1 ──
  const passDns = (id) => {
    setProviderId(id)
    setDnsMode('existing')
    setCreatedProviderId(null)
    onResume?.({ providerId: id })
    goTo(1)
  }

  const nextDns = () => run(async () => {
    setDnsVerdict(null)
    let id = providerId
    if (dnsMode === 'new' || !usableProviders.length) {
      const problem = dnsProviderProblem({ formData: dnsForm, provider: null, providerTypes, t })
      if (problem) { setError(problem); return }
      const body = { name: dnsForm.name.trim(), credentials: dnsForm.credentials, is_default: dnsForm.is_default }
      if (createdProviderId) {
        // Corriger after the creation: the same provider, every value sent again (its secret with its target)
        const saved = dataOf(await acmeService.updateDnsProvider(createdProviderId, body))
        id = createdProviderId
        setProviders((list) => list.map((p) => (sameId(p.id, id) ? { ...p, ...saved } : p)))
      } else {
        const saved = dataOf(await acmeService.createDnsProvider({ ...body, provider_type: dnsForm.provider_type }))
        id = saved.id
        setCreatedProviderId(id)
        setProviders((list) => [...list, saved])
        onResume?.({ providerId: id })
      }
    }
    if (id == null) { setError(t(`${P}dnsChoose`)); return }
    try {
      await acmeService.testDnsProvider(id)
    } catch (e) {
      if (!isConnectionTestFailure(e)) throw e
      const reason = testFailureReason(e)
      // A secret this node cannot read is not fixed by retrying: no way past it here
      if (reason === 'secret_unreadable') { setError(e.message); return }
      setDnsVerdict({ id, message: e.message, reason })
      return
    }
    passDns(id)
  })

  // ── Step 2 ──
  // One zone's outcome, as the locale writes « zone: reason »; the server's reason is shown as it came
  const zoneLine = (n) => t(`${P}zoneMessage`, { zone: n.zone, message: n.message })
  const sameProvider = domains.filter((d) => sameId(d.dns_provider_id, providerId))
  const typed = normalizeZones(zonesText)
  const sameZones = new Set(sameProvider.map((d) => bareZone(d.domain)))
  const elsewhere = typed.map((zone) => ({ zone, domain: domains.find((d) => bareZone(d.domain) === zone && !sameId(d.dns_provider_id, providerId)) }))
    .filter((e) => e.domain)
  const fresh = typed.filter((z) => !sameZones.has(z) && !elsewhere.some((e) => e.zone === z))
  const firstZone = [...sameProvider.map((d) => bareZone(d.domain)), ...elsewhere.map((e) => e.zone)][0] || ''

  const createZones = async (zones, notes) => {
    let made = 0
    const gone = []
    for (const zone of zones) {
      try {
        const saved = dataOf(await acmeService.createDomain({ domain: zone, dns_provider_id: providerId, is_wildcard_allowed: wildcard }))
        setDomains((list) => [...list, saved])
        made += 1
        gone.push(zone)
      } catch (e) {
        notes.push({ zone, message: e.message })
        // Already registered (here or elsewhere): out of the list, the other zones go on
        if (e?.status === 409) gone.push(zone)
      }
    }
    setZonesText((text) => normalizeZones(text).filter((z) => !gone.includes(z)).join('\n'))
    return made
  }

  const finishZones = (made, notes) => {
    const usable = sameProvider.length + elsewhere.length + made
    if (!usable) { setError(notes.length ? notes.map((n) => zoneLine(n)).join(' ') : t(`${P}zonesRequired`)); return }
    goTo(2, notes)
  }

  const nextZones = () => run(async () => {
    setZoneVerdict(null)
    if (!sameProvider.length && !elsewhere.length && !fresh.length) { setError(t(`${P}zonesRequired`)); return }
    // Tested before it is saved: a zone the provider cannot write is not created unless asked
    const passed = []
    const failed = []
    const notes = []
    for (const zone of fresh) {
      try {
        await acmeService.testDomainAccess(zone, providerId)
        passed.push(zone)
      } catch (e) {
        if (isConnectionTestFailure(e) && testFailureReason(e) !== 'secret_unreadable') failed.push({ zone, message: e.message })
        else notes.push({ zone, message: e.message })
      }
    }
    const made = await createZones(passed, notes)
    if (failed.length) { setZoneVerdict({ failed, notes, made }); return }
    finishZones(made, notes)
  })

  const forceZones = () => run(async () => {
    const { failed, notes, made } = zoneVerdict
    setZoneVerdict(null)
    const more = [...notes]
    const added = await createZones(failed.map((f) => f.zone), more)
    finishZones(made + added, more)
  })

  // ── Step 3 ──
  const account = accounts.find((a) => sameId(a.id, accountId))
  const directoryUrl = presetDirectoryUrl(preset, { token, url: customUrl })
  const creating = acctMode === 'new' || !accounts.length
  // An existing account not yet registered agrees to its CA's terms (and binds its EAB) here too
  const unregistered = !creating && !!account && !account.is_registered
  const probeKey = creating ? directoryUrl : unregistered ? `account:${account.id}` : null
  const probed = probe && probeKey && probe.url === probeKey ? probe : null
  // The terms are agreed for the directory whose answer showed them: none to agree before it answered
  const probeOk = !!probed && !probed.error
  const tosNeeded = probeOk && !!probed.terms_of_service
  useEffect(() => { setTosAccepted(false) }, [probeKey])
  const eabShown = creating ? preset.eab || !!probed?.eab_required : unregistered && !!probed?.eab_required && !account.eab_hmac_key_set
  const holder = accounts.find((a) => sameId(a.id, settings.proxy_acme_account_id))
  const plannedActivation = acctMode === 'existing' && account ? proxyActivation(account, settings)
    : settings.proxy_acme_account_id == null ? 'free' : 'other'
  const othersExist = accounts.some((a) => acctMode === 'new' || !sameId(a.id, accountId))
  const needsEmail = acctMode === 'new' || (account && !account.is_registered)
  const caName = probed?.ca_name || (creating ? preset.name || hostOf(directoryUrl) : hostOf(account?.directory_url))
  // An existing account keeps its own contact unless another one is typed
  const contactEmail = acctMode === 'existing' && account && !email.trim() ? (account.email || '') : email.trim()

  // `url` keys the answer: a directory URL, or `account:<id>` for an existing account's own directory
  const probeUrl = async (url, body = { url }) => {
    const seq = ++probeSeq.current
    if (!url) { setProbe(null); return }
    try {
      const data = dataOf(await acmeService.testProxyConnection(body))
      if (seq === probeSeq.current) setProbe({ url, ...data })
    } catch (e) {
      if (seq === probeSeq.current) setProbe({ url, error: e.message })
    }
  }

  // The account this dialog created keeps its label only for its own URL; for another URL it is a new account's rival
  const takenLabels = (url) => accounts
    .filter((a) => !(sameId(a.id, createdAccount?.id) && createdAccount?.directory_url === url)).map((a) => a.label)

  // EAB credentials belong to one CA: typed for one, never sent to another
  const clearEab = () => { setEabKid(''); setEabHmac('') }
  const chooseMode = (mode) => { setAcctMode(mode); clearEab() }
  const chooseAccount = (id) => { setAccountId(id); clearEab() }

  const pickPreset = (id) => {
    const next = caPreset(id)
    setPresetId(id)
    setTosAccepted(false)
    if (id !== presetId) clearEab()
    if (!labelTouched) {
      const base = next.name || hostOf(customUrl)
      setLabel(base ? uniqueLabel(base, takenLabels(presetDirectoryUrl(next, { token, url: customUrl }))) : '')
    }
    if (!next.custom && !next.token) probeUrl(next.directoryUrl)
    else if (next.token) probeUrl(presetDirectoryUrl(next, { token }))
    else probeUrl(presetDirectoryUrl(next, { url: customUrl }))
  }

  // The preset chosen at the opening is probed too: its terms and EAB show before anything is created
  useEffect(() => {
    if (step !== 2 || !probeKey || probe?.url === probeKey) return
    if (creating) probeUrl(directoryUrl)
    else probeUrl(probeKey, { acmeAccountId: account.id })
  }, [step, acctMode, unregistered ? account.id : null]) // eslint-disable-line react-hooks/exhaustive-deps

  const enableOwnPath = async (acct) => {
    try {
      return dataOf(await acmeService.updateCaAccount(acct.id, { proxy_enabled: true }))
    } catch (e) {
      if (e?.status !== 400 || !/already in use/i.test(e.message || '')) throw e
    }
    // The slug derived from the label is another account's: -2, -3… until one is free
    for (let n = 2; n <= SLUG_TRIES; n++) {
      try {
        return dataOf(await acmeService.updateCaAccount(acct.id, { proxy_enabled: true, proxy_slug: suffixedSlug(acct.label, n) }))
      } catch (e) {
        if (e?.status !== 400 || !/already in use/i.test(e.message || '')) throw e
      }
    }
    throw new Error(t(`${P}slugExhausted`))
  }

  const keepAccount = (acct) => {
    setAccounts((list) => (list.some((a) => sameId(a.id, acct.id)) ? list.map((a) => (sameId(a.id, acct.id) ? { ...a, ...acct } : a)) : [...list, acct]))
  }

  const nextAccount = () => run(async () => {
    const isNew = acctMode === 'new' || !accounts.length
    if (!isNew && !account) { setError(t(`${P}accountChoose`)); return }
    if (needsEmail || isNew) {
      const problem = contactEmailProblem(contactEmail)
      if (problem) { setError(t(problem === 'private' ? `${P}emailPrivate` : `${P}emailInvalid`)); return }
    }
    let acct = account
    const typed = eabKid.trim() && eabHmac.trim() ? { eab_kid: eabKid.trim(), eab_hmac_key: eabHmac.trim() } : null
    const eabTyped = eabShown ? typed : null
    if (unregistered) {
      if (eabShown && !eabTyped) { setError(t(`${P}eabFieldsRequired`)); return }
      if (tosNeeded && !tosAccepted) { setError(t(`${P}tosRequired`)); return }
    }
    if (isNew) {
      if (!directoryUrl) { setError(t(preset.token ? `${P}haricaTokenRequired` : `${P}urlRequired`)); return }
      if (!label.trim()) { setError(t(`${P}labelRequired`)); return }
      if (eabShown && (!eabKid.trim() || !eabHmac.trim()) && !(createdAccount?.directory_url === directoryUrl && createdAccount.eab_hmac_key_set)) {
        setError(t(`${P}eabFieldsRequired`)); return
      }
      if (tosNeeded && !tosAccepted) { setError(t(`${P}tosRequired`)); return }
    }
    // 1. The CA answers, and says whether it binds accounts to EAB
    const tested = dataOf(await acmeService.testProxyConnection(isNew ? { url: directoryUrl } : { acmeAccountId: acct.id }).catch((e) => {
      throw new Error(isConnectionTestFailure(e) ? t(`${P}caUnreachable`, { message: e.message }) : e.message)
    }))
    if (unregistered) {
      setProbe({ url: probeKey, ...tested })
      if (tested?.terms_of_service && !tosAccepted) { setError(t(`${P}tosRequired`)); return }
      if (tested?.eab_required && !acct.eab_hmac_key_set && !eabTyped) {
        // The CA asks EAB only now: the fields show, and what was typed for another CA is not reused
        if (!eabShown) clearEab()
        setError(t(`${P}eabFieldsRequired`)); return
      }
      // The EAB goes on the account before newAccount, which sends it
      if (eabTyped) {
        acct = { ...acct, ...dataOf(await acmeService.updateCaAccount(acct.id, eabTyped)) }
        keepAccount(acct)
      }
    }
    if (isNew) {
      setProbe({ url: directoryUrl, ...tested })
      if (tested?.terms_of_service && !tosAccepted) { setError(t(`${P}tosRequired`)); return }
      if (tested?.eab_required && (!eabKid.trim() || !eabHmac.trim()) && !(createdAccount?.directory_url === directoryUrl && createdAccount.eab_hmac_key_set)) {
        setError(t(`${P}eabFieldsRequired`)); return
      }
      const eab = (eabShown || tested?.eab_required) && typed ? typed : {}
      // 2. The account: created once; after a failed registration the same one is corrected (its URL cannot change)
      if (createdAccount && createdAccount.directory_url === directoryUrl) {
        const body = { email: contactEmail, ...eab, ...(label.trim() !== createdAccount.label ? { label: label.trim() } : {}) }
        acct = dataOf(await acmeService.updateCaAccount(createdAccount.id, body))
      } else {
        acct = dataOf(await acmeService.createCaAccount({ directory_url: directoryUrl, label: label.trim(), email: contactEmail, ...eab }))
        // The account left behind is told once, and only once its replacement exists
        const left = createdAccount
        if (left) setAbandoned((list) => (list.some((a) => sameId(a.id, left.id)) ? list : [...list, left]))
        onResume?.({ accountId: acct.id })
      }
      setCreatedAccount(acct)
      keepAccount(acct)
      setAccountId(acct.id)
    }
    // 3. Registered with the CA (newAccount, terms agreed), never through the proxy's own registration
    if (!acct.is_registered) {
      const res = dataOf(await acmeService.registerCaAccount(acct.id, contactEmail))
      acct = { ...acct, ...(res?.account || {}), is_registered: true }
      keepAccount(acct)
    }
    // 4. Activation: decided on the settings read again now, never on the copy the page had (empty if its read failed)
    let current = settings
    if (proxyActivation(acct, settings) !== 'slug') {
      try {
        current = dataOf(await acmeService.getClientSettings()) || {}
      } catch (e) {
        setError(t(`${P}settingsReadFailed`, { message: e?.message || '' })); return
      }
      setSettings(current)
    }
    const kind = proxyActivation(acct, current)
    if (kind === 'free') {
      await acmeService.updateClientSettings({ proxy_acme_account_id: acct.id })
      setSettings((s) => ({ ...s, proxy_acme_account_id: acct.id }))
    } else if (kind === 'other') {
      acct = { ...acct, ...(await enableOwnPath(acct)) }
      keepAccount(acct)
    }
    setAccountId(acct.id)
    setAcctMode('existing')
    onResume?.({ accountId: acct.id })
    goTo(3)
  })

  const deleteAbandoned = async (acct) => {
    const confirmed = await showConfirm(t(`${P}abandonedDeleteConfirm`, { label: acct.label }), {
      title: t('common.confirmDelete'), confirmText: t('common.delete'), variant: 'danger',
    })
    if (!confirmed) return
    run(async () => {
      await acmeService.deleteCaAccount(acct.id)
      setAbandoned((list) => list.filter((a) => !sameId(a.id, acct.id)))
      setAccounts((list) => list.filter((a) => !sameId(a.id, acct.id)))
    })
  }

  // ── Step 4 ──
  const proxyBase = publicBaseUrl(settings.acme_proxy_public_base_url, '/acme/proxy')
  const proxyUrl = proxyDirectoryUrl(proxyBase, account)
  // The contact the account holds (as step 3 set it), else the one typed there
  const snippetEmail = account?.email || email.trim()
  const snippets = useMemo(() => buildProxySnippets({ directoryUrl: proxyUrl, domain: firstZone, email: snippetEmail, eab: eabRequired }),
    [proxyUrl, firstZone, snippetEmail, eabRequired])
  const snippet = snippets.find((s) => s.id === snippetId) || snippets[0]
  const copyText = async (value) => { if (await copy(value)) showSuccess(t('common.copied')) }

  const stepLabels = [t(`${P}stepDns`), t(`${P}stepDomains`), t(`${P}stepAccount`), t(`${P}stepClients`)]
  const verdictReason = (v) => (v.reason && v.reason !== 'failed' ? ` (${v.reason})` : '')

  const renderDns = () => (
    <div className="form-fields">
      {usableProviders.length > 0 && (
        // The step's title already says « DNS provider »: the choice keeps its name for assistive technology only
        <ChoiceField name="proxy-wizard-dns-mode" legend={<span className="sr-only">{t(`${P}dnsMode`)}</span>} value={dnsMode} onChange={(v) => { setDnsMode(v); setDnsVerdict(null) }}
          options={[{ value: 'existing', label: t(`${P}dnsExisting`) }, { value: 'new', label: t(`${P}dnsNew`) }]} disabled={busy} />
      )}
      {dnsMode === 'existing' && usableProviders.length > 0 ? (
        <Select id="proxy-wizard-provider" label={t(`${P}dnsProvider`)} full value={providerId == null ? '' : String(providerId)}
          onChange={(v) => { setProviderId(v ? Number(v) : null); setDnsVerdict(null) }}
          options={providers.map((p) => NO_TXT_TYPES.includes(p.provider_type)
            ? { value: String(p.id), label: t(`${P}dnsManualUnusable`, { name: p.name }), disabled: true }
            : { value: String(p.id), label: p.is_default ? `${p.name} (${t('common.default')})` : p.name })} />
      ) : (
        <DnsProviderFields formData={dnsForm} setFormData={setDnsForm} provider={null} providerTypes={providerTypes}
          idPrefix="proxy-wizard-dns" prefillName autoFocus={false} lockType={!!createdProviderId} />
      )}
    </div>
  )

  const renderDomains = () => (
    <div className="form-fields">
      <fieldset className="field full">
        <legend>{t(`${P}zonesLinked`, { name: provider?.name || '' })}</legend>
        {sameProvider.length ? sameProvider.map((d) => (
          <label key={d.id ?? d.domain} className="checkbox-line"><input type="checkbox" checked disabled readOnly />{d.domain}</label>
        )) : <small>{t(`${P}zonesNone`)}</small>}
      </fieldset>
      <Textarea id="proxy-wizard-zones" label={t(`${P}zonesAdd`)} hint={t(`${P}zonesHint`)} mono rows={3} value={zonesText}
        placeholder="example.com" onChange={(e) => setZonesText(e.target.value)} disabled={busy} />
      {elsewhere.length > 0 && (
        <div className="field full" data-testid="proxy-wizard-zones-elsewhere">
          {elsewhere.map((e) => <Notice key={e.zone} role="status">{t(`${P}zoneElsewhere`, { zone: e.zone, name: e.domain.dns_provider_name || '' })}</Notice>)}
        </div>
      )}
      <label className="checkbox-line field full">
        <input type="checkbox" id="proxy-wizard-wildcard" checked={wildcard} onChange={(e) => setWildcard(e.target.checked)} disabled={busy} />
        {t(`${P}wildcard`)}
      </label>
      {singleTxt && <div className="field full"><Notice tone="warn">{t(`${P}singleTxt`, { name: provider?.name || '' })}</Notice></div>}
    </div>
  )

  const eabFields = () => eabShown && (
    <>
      <Input id="proxy-wizard-eab-kid" label={t(`${P}eabKid`)} value={eabKid} onChange={(e) => setEabKid(e.target.value)}
        hint={creating && preset.id === 'gts' ? t(`${P}gtsEabHint`) : t(`${P}eabHint`)} />
      <Input id="proxy-wizard-eab-hmac" label={t(`${P}eabHmac`)} type="password" autoComplete="new-password" value={eabHmac}
        onChange={(e) => setEabHmac(e.target.value)} />
    </>
  )

  const termsBlock = () => (
    <>
      {probed?.error && <div className="field full"><Notice tone="warn" role="status">{t(`${P}caUnreachable`, { message: probed.error })}</Notice></div>}
      <div className="field full">
        {tosNeeded && (
          <a className="text-link" href={probed.terms_of_service} target="_blank" rel="noopener noreferrer" data-testid="proxy-wizard-tos">{t(`${P}tosLink`, { ca: caName })}</a>
        )}
        {probeOk && !tosNeeded ? <small data-testid="proxy-wizard-tos-none">{t(`${P}tosNone`, { ca: caName })}</small> : (
          <label className="checkbox-line">
            <input type="checkbox" id="proxy-wizard-tos-accept" checked={tosAccepted} disabled={!tosNeeded || busy}
              onChange={(e) => setTosAccepted(e.target.checked)} />
            {t(`${P}tosAccept`, { ca: caName })}
          </label>
        )}
      </div>
    </>
  )

  const renderAccount = () => {
    const isNew = creating
    return (
      <div className="form-fields">
        {accounts.length > 0 && (
          <ChoiceField name="proxy-wizard-account-mode" legend={t(`${P}accountMode`)} value={acctMode} onChange={chooseMode} disabled={busy}
            options={[{ value: 'existing', label: t(`${P}accountExisting`) }, { value: 'new', label: t(`${P}accountNew`) }]} />
        )}
        {!isNew ? (
          <>
            <Select id="proxy-wizard-account" label={t(`${P}account`)} full value={accountId == null ? '' : String(accountId)}
              onChange={(v) => chooseAccount(v ? Number(v) : null)} hint={account?.directory_url}
              options={accounts.map((a) => ({ value: String(a.id), label: `${a.label}${a.is_registered ? '' : `: ${t('acme.notRegistered')}`}` }))} />
            {unregistered && (
              <>
                <Input id="proxy-wizard-email" label={t(`${P}email`)} type="email" full required value={email} placeholder={account.email || ''}
                  hint={t(`${P}emailHint`)} onChange={(e) => setEmail(e.target.value)} />
                {eabFields()}
                {termsBlock()}
              </>
            )}
          </>
        ) : (
          <>
            <ChoiceField name="proxy-wizard-preset" legend={t(`${P}preset`)} value={presetId} onChange={pickPreset} disabled={busy}
              options={ACME_CA_PRESETS.map((p) => ({ value: p.id, label: p.name || t(`${P}presetOther`) }))} />
            {preset.token && (
              <Input id="proxy-wizard-harica-token" label={t(`${P}haricaToken`)} full value={token} hint={t(`${P}haricaHint`)}
                onChange={(e) => setToken(e.target.value)} onBlur={() => probeUrl(presetDirectoryUrl(preset, { token }))} />
            )}
            {preset.custom && (
              <Input id="proxy-wizard-url" label={t(`${P}directoryUrl`)} full value={customUrl} placeholder="https://acme.example.net/directory"
                onChange={(e) => setCustomUrl(e.target.value)}
                onBlur={() => {
                  probeUrl(presetDirectoryUrl(preset, { url: customUrl }))
                  if (!labelTouched && hostOf(customUrl)) setLabel(uniqueLabel(hostOf(customUrl), takenLabels(presetDirectoryUrl(preset, { url: customUrl }))))
                }} />
            )}
            {directoryUrl && !preset.custom && <p className="field full small muted mono" data-testid="proxy-wizard-directory">{directoryUrl}</p>}
            <Input id="proxy-wizard-email" label={t(`${P}email`)} type="email" required value={email} hint={t(`${P}emailHint`)}
              onChange={(e) => setEmail(e.target.value)} />
            <Input id="proxy-wizard-label" label={t(`${P}label`)} required value={label}
              onChange={(e) => { setLabel(e.target.value); setLabelTouched(true) }} />
            {eabFields()}
            {termsBlock()}
          </>
        )}
        {plannedActivation === 'free' && othersExist && (
          <div className="field full"><Notice tone="warn" role="status">{t(`${P}defaultPathFallback`)}</Notice></div>
        )}
        {plannedActivation === 'other' && (
          <div className="field full"><Notice role="status">{t(`${P}ownPath`, { name: holder?.label || '' })}</Notice></div>
        )}
        {abandoned.length > 0 && (
          <div className="field full">
            {abandoned.map((a) => (
              <Notice key={a.id} tone="warn" role="status">
                {t(`${P}abandoned`, { label: a.label, url: a.directory_url })}{' '}
                {canDelete && <Btn tone="danger" icon="close" onClick={() => deleteAbandoned(a)}>{t('common.delete')}</Btn>}
              </Notice>
            ))}
          </div>
        )}
      </div>
    )
  }

  const renderClients = () => (
    <div className="form-fields">
      <div className="field full">
        <span>{t(`${P}proxyUrl`)}</span>
        <div className="command-line wizard-url" style={{ margin: 0 }}>
          <code className="mono" data-testid="proxy-wizard-url">{proxyUrl}</code>
          <IconBtn icon="copy" label={t(`${P}copyUrl`)} onClick={() => copyText(proxyUrl)} />
        </div>
        <small>{t(`${P}trustUcm`)}</small>
      </div>
      {eabRequired && (
        <div className="field full">
          <Notice tone="warn" role="status">
            {t(`${P}eabUcm`)}{' '}
            <button type="button" className="text-link" onClick={onOpenEab}>{t(`${P}eabUcmLink`)}</button>
          </Notice>
        </div>
      )}
      <fieldset className="field full">
        <legend>{t(`${P}clients`)}</legend>
        <div className="segmented" role="group" aria-label={t(`${P}clients`)}>
          {PROXY_SNIPPET_IDS.map((id) => (
            <button key={id} type="button" aria-pressed={snippet.id === id} onClick={() => setSnippetId(id)}>{SNIPPET_LABELS[id]}</button>
          ))}
        </div>
        {/* Every client's panel sits in the same cell: the block keeps the tallest one's height from tab to tab */}
        <div className="wizard-snippets">
          {snippets.map((sn) => {
            const out = sn.id !== snippet.id
            return (
              <div key={sn.id} className="wizard-snippet" data-snippet={sn.id} aria-hidden={out || undefined} inert={out || undefined}>
                {sn.parts.map((part) => (
                  <div key={part.id} className="field full">
                    {part.path && <small className="mono">{part.path}</small>}
                    <pre className="code-preview" data-testid={out ? undefined : `proxy-wizard-snippet-${sn.id}-${part.id}`} style={{ margin: 0, whiteSpace: 'pre', overflowX: 'auto' }}>{part.code}</pre>
                    <div className="actions">
                      <Btn icon="copy" onClick={() => copyText(part.code)}>{t('common.copy')}</Btn>
                    </div>
                  </div>
                ))}
              </div>
            )
          })}
        </div>
      </fieldset>
    </div>
  )

  // A refusal or a failed test shows at the head of the step, in view and focused, its choices with it
  const problem = () => (
    <div className="wizard-problem" ref={problemRef} tabIndex={-1} data-testid="proxy-wizard-problem">
      {error && <Notice tone="bad" role="alert" id="proxy-wizard-error">{error}</Notice>}
      {step === 0 && dnsVerdict && (
        <>
          <Notice tone="bad" role="alert">{t(`${P}testFailed`, { message: dnsVerdict.message })}{verdictReason(dnsVerdict)}</Notice>
          <div className="actions">
            <Btn icon="left" onClick={() => setDnsVerdict(null)}>{t(`${P}fix`)}</Btn>
            <Btn icon="right" onClick={() => passDns(dnsVerdict.id)}>{t(`${P}continueAnyway`)}</Btn>
          </div>
        </>
      )}
      {step === 1 && zoneVerdict && (
        <>
          <Notice tone="bad" role="alert">
            <span style={{ display: 'block' }}>{t(`${P}testFailedZones`)}</span>
            {zoneVerdict.failed.map((f) => <span key={f.zone} style={{ display: 'block' }}>{zoneLine(f)}</span>)}
          </Notice>
          <div className="actions">
            <Btn icon="left" onClick={() => setZoneVerdict(null)}>{t(`${P}fix`)}</Btn>
            <Btn icon="right" onClick={forceZones} disabled={busy}>{t(`${P}continueAnyway`)}</Btn>
          </div>
        </>
      )}
    </div>
  )
  const problemShown = !!error || (step === 0 && !!dnsVerdict) || (step === 1 && !!zoneVerdict)

  const bodies = [renderDns, renderDomains, renderAccount, renderClients]
  const nexts = [nextDns, nextZones, nextAccount]

  return (
    <AtelierDialog title={t(`${P}title`)} size="wide" onClose={requestClose} testId="acme-proxy-wizard">
      <Steps steps={stepLabels.map((l, i) => ({ id: i, label: l }))} current={step} label={t(`${P}progress`)}
        onGo={busy ? undefined : (i) => goTo(i)} />
      <h3 className="section-title" id="proxy-wizard-step-title" tabIndex={-1} ref={titleRef}>{stepLabels[step]}</h3>
      <p className="small muted wizard-intro">{t(`${P}intro${step}`)}</p>
      {carried.length > 0 && (
        <Notice tone="warn" role="status">
          {carried.map((n) => <span key={n.zone} style={{ display: 'block' }}>{zoneLine(n)}</span>)}
        </Notice>
      )}
      {problemShown && problem()}
      {bodies[step]()}
      <div className="modal-actions">
        <small className="muted" style={{ marginRight: 'auto' }}>{t(`${P}keptNote`)}</small>
        <button type="button" className="btn" data-action="close-modal" onClick={requestClose} disabled={busy || undefined}>{t('common.close')}</button>
        {step > 0 && <Btn icon="left" onClick={() => goTo(step - 1)} disabled={busy || undefined}>{t(`${P}previous`)}</Btn>}
        {step < LAST
          ? <Btn tone="primary" write icon="right" id="proxy-wizard-next" onClick={nexts[step]} disabled={busy || undefined} aria-busy={busy || undefined}>{t(`${P}next`)}</Btn>
          : <Btn tone="primary" write={false} icon="check" id="proxy-wizard-finish" onClick={onFinish}>{t(`${P}finish`)}</Btn>}
      </div>
    </AtelierDialog>
  )
}
