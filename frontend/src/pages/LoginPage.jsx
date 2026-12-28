/**
 * Sign-in page and lock screen, in the sign-in frame.
 *
 * AuthContext.checkSession() runs on mount (mTLS auto-login lands in the console
 * at once). Otherwise the page goes: init → form (username and password, or one of
 * the other doors: SSO, LDAP, client certificate, security key) → 2fa when asked.
 * A session locked by hand or after inactivity (lib/sessionLock) shows the same form for
 * the same account, read-only username, says which lock it was, and returns to ?next= once
 * signed in again. While the server holds it locked, the screen offers that account's own
 * unlock methods together (password, client certificate, passkey) and nothing else opens it.
 */
import { Fragment, useState, useEffect, useRef, useCallback } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate, Link, useSearchParams } from 'react-router'
import { useAuth, useNotification } from '../contexts'
import { AuthFrame, AuthField } from '../components/auth/AuthFrame'
import { formatBackupCode, isBackupCode } from '../lib/backupCode'
import { describedBy } from '../components/auth/describedBy'
import { Icon } from '../components/atelier/Icon'
import { authMethodsService } from '../services/auth-methods.service'
import { authService } from '../services/auth.service'
import { safeNext } from '../navigation/safeNext'
import { readLock, clearLock, takeJustLocked, takeSignedOut, SESSION_LOCKED_PROBLEM } from '../lib/sessionLock'
import { roleLabel, roleInSentence } from '../lib/roleLabel'
import { focusPageTitle } from '../lib/focusPageTitle'
import {
  NO_ANSWER_RETRY_S, NO_ANSWER_TRIES, isMaintenanceRefusal, isNoAnswer, isRestoreMaintenance, maintenanceRetrySeconds,
} from './loginMaintenance'

const STORAGE_KEY = 'ucm_last_username'
const STORAGE_AUTH_METHOD_KEY = 'ucm_last_auth_method'
const SSO_RETRY_BASE_MS = 2000
const SSO_RETRY_MAX_MS = 30000
const NO_EVENT = { preventDefault() {} }
const PROTOCOLS = { oauth2: 'OAuth 2.0', saml: 'SAML 2.0', ldap: 'LDAP' }

const toProviderList = (ssoData) => (Array.isArray(ssoData?.data) ? ssoData.data : [])
const providerName = (p) => p.display_name || p.name

// The server's lock of this session, once the lock this tab sent was answered: { methods, ... } or null.
// A verify that still finds the session open is asked again a few times (another tab's lock in flight).
const SERVER_LOCK_TRIES = 4
const SERVER_LOCK_RETRY_MS = 400
async function fetchServerLock(username) {
  await authService.whenLocked?.()
  for (let attempt = 0; attempt < SERVER_LOCK_TRIES; attempt += 1) {
    const response = await authService.verifySession()
    const data = response?.data || response
    if (data?.locked?.username) return data.locked.username === username ? data.locked : null
    if (data?.authenticated !== true) return null
    await new Promise(resolve => setTimeout(resolve, SERVER_LOCK_RETRY_MS))
  }
  return null
}

const isLockedRefusal = (error) => error?.status === 401 && error?.data?.type === SESSION_LOCKED_PROBLEM

// A name as typed, held to a line or two of the card; cut between characters, never inside one
const NAME_MAX = 40
const shortName = (name) => {
  const chars = [...name]
  return chars.length > NAME_MAX ? `${chars.slice(0, NAME_MAX - 1).join('')}…` : name
}

const initialsOf = (name) => (name || '?').trim().split(/\s+/).map(w => w[0]).join('').slice(0, 2).toUpperCase()

// The LDAP provider the saved username last signed in with, if still offered
const savedLdapProvider = (providers) => {
  try {
    const saved = JSON.parse(localStorage.getItem(STORAGE_AUTH_METHOD_KEY) || '{}')
    if (saved.method !== 'ldap' || !saved.providerId) return null
    return providers.find(p => p.id === saved.providerId) || null
  } catch {
    return null
  }
}

export default function LoginPage() {
  const { t, i18n } = useTranslation()
  const navigate = useNavigate()
  const [searchParams] = useSearchParams()
  // Where to go after signing in: a known internal page from ?next=, else the dashboard.
  const requested = safeNext(searchParams.get('next'))
  const landing = requested || '/dashboard'
  const [rateLimit, setRateLimit] = useState(null)
  // { restoring, seconds }: seconds counts down to the next attempt, null when none is planned
  const [maintenance, setMaintenance] = useState(null)
  const maintenanceRetry = useRef(null)
  // The maintenance waited out, kept across its planned attempts: { restoring, lost }
  const outage = useRef(null)
  const latestAttempt = useRef({})
  const { login, sessionChecked } = useAuth()
  const { showSuccess, showInfo } = useNotification()
  const passwordRef = useRef(null)
  const usernameRef = useRef(null)
  const codeRef = useRef(null)
  const titleRef = useRef(null)

  // The account of a locked session (by hand or after inactivity): unlocked by the same account only
  const [locked, setLocked] = useState(readLock)
  const lockedRef = useRef(locked)
  lockedRef.current = locked
  // The lock as the server holds it: the account's unlock methods; null when the session is gone
  const [serverLock, setServerLock] = useState(null)

  // State machine: 'init' | 'form' | '2fa' | 'ldap'
  const [step, setStep] = useState('init')
  const [username, setUsername] = useState(() => locked?.username || '')
  // Read by the SSO retry, which outlives the render that started it
  const stepRef = useRef(step)
  stepRef.current = step
  const [password, setPassword] = useState('')
  const [reveal, setReveal] = useState(false)
  const [totpCode, setTotpCode] = useState('')
  const [useBackupCode, setUseBackupCode] = useState(false)
  const [twoFactorMethods, setTwoFactorMethods] = useState(['totp'])
  // Which door asked for the second factor: 'password' or 'ldap'
  const twoFactorFrom = useRef('password')
  const [loading, setLoading] = useState(false)
  const [statusMessage, setStatusMessage] = useState('')
  // One message for the attempt refused, shown in the card; field errors beside their field
  const [formError, setFormErrorText] = useState('')
  // The security key's own refusal, under its button: { name } tried, or the { text } of an outage
  const [keyError, setKeyError] = useState(null)
  // One refusal on screen: each attempt that sets or clears the form's clears the key's
  const setFormError = (text) => { setKeyError(null); setFormErrorText(text) }
  const [fieldErrors, setFieldErrors] = useState({})
  const [emailConfigured, setEmailConfigured] = useState(false)
  // The field to focus once the form is enabled again (after a refusal or a switch of account)
  const [focusNext, setFocusNext] = useState(null)
  // A polite announcement of the page itself (the lock that just happened)
  const [announce, setAnnounce] = useState('')
  const arrivedLocked = useRef(Boolean(locked) && takeJustLocked())
  // A sign-out that just happened: said once, the title focused
  const arrivedSignedOut = useRef(!locked && takeSignedOut())
  const [globalMethods, setGlobalMethods] = useState(null)
  const [preferKey, setPreferKey] = useState(false)
  // The user has started on the form: a late provider load no longer switches it
  const touched = useRef(false)

  // SSO state
  const [ssoProviders, setSsoProviders] = useState([])
  const [ssoLoadFailed, setSsoLoadFailed] = useState(false)
  const [selectedLdapProvider, setSelectedLdapProvider] = useState(null)

  // Save helpers
  const saveUsername = (name) => {
    if (name) {
      try { localStorage.setItem(STORAGE_KEY, name) } catch {}
    }
  }
  const saveAuthMethod = (method, providerId = null) => {
    try { localStorage.setItem(STORAGE_AUTH_METHOD_KEY, JSON.stringify({ method, providerId })) } catch {}
  }
  const saveTwoFactorMethod = () => {
    if (twoFactorFrom.current === 'ldap') saveAuthMethod('ldap', selectedLdapProvider?.id)
    else saveAuthMethod('password')
  }

  const getSavedAuthMethod = () => {
    try { return JSON.parse(localStorage.getItem(STORAGE_AUTH_METHOD_KEY) || '{}').method || null } catch { return null }
  }

  // The design's greeting: the account's name and role, as far as the answer gives them
  const welcome = (userData, who) => {
    const u = userData?.user || {}
    const name = u.full_name || u.username || who || ''
    const role = roleInSentence(t, u.custom_role_name || u.role, i18n?.language)
    showSuccess(role ? t('auth.page.signedIn', { name, role }) : t('auth.page.signedInNoRole', { name }))
  }

  // Signed in: the lock is lifted; another account than the locked one starts on the dashboard
  const finish = (who) => {
    const lockedAs = lockedRef.current?.username
    clearLock()
    navigate(lockedAs && who && who !== lockedAs ? '/dashboard' : landing)
    focusPageTitle()
  }

  // ═══════════════════════════════════════════════════
  // INIT: After AuthContext finishes session check,
  // if we're still here (not auto-logged in), detect methods
  // ═══════════════════════════════════════════════════
  useEffect(() => {
    if (!sessionChecked) return

    // A lock the session check found on the server (a new tab of a locked session)
    if (!lockedRef.current) {
      const adopted = readLock()
      if (adopted) {
        lockedRef.current = adopted
        setLocked(adopted)
        setUsername(adopted.username)
      }
    }
    const lockedAs = lockedRef.current?.username

    // Load saved username (the locked account wins)
    let lastUsername = ''
    try { lastUsername = localStorage.getItem(STORAGE_KEY) || '' } catch {}
    if (lastUsername && !lockedRef.current) setUsername(lastUsername)
    setPreferKey(Boolean(lastUsername) && getSavedAuthMethod() === 'webauthn')

    // Check email config
    authService.isEmailConfigured()
      .then(data => setEmailConfigured(data?.data?.configured === true))
      .catch(() => {})

    // Load SSO providers + detect global auth methods in parallel.
    // Settled independently: a failed /auth/methods must not discard the
    // providers, and a failed /sso/available is retried by the effect below.
    Promise.allSettled([
      authService.getSsoProviders(),
      authMethodsService.detectMethods(null),
      lockedAs ? fetchServerLock(lockedAs) : Promise.resolve(null),
    ]).then(([ssoResult, methodsResult, lockResult]) => {
      if (lockResult.status === 'fulfilled' && lockResult.value) setServerLock(lockResult.value)
      // SSO providers
      let providers = []
      if (ssoResult.status === 'fulfilled') {
        providers = toProviderList(ssoResult.value)
      } else {
        setSsoLoadFailed(true)
      }
      setSsoProviders(providers)

      // Global methods (no username - detects cert presence)
      const methods = methodsResult.status === 'fulfilled' ? methodsResult.value : null
      setGlobalMethods(methods)

      // Restore saved LDAP provider
      const ldapProvider = lastUsername ? savedLdapProvider(providers) : null
      if (ldapProvider) {
        setSelectedLdapProvider(ldapProvider)
        if (!lockedRef.current) {
          setStep('ldap')
          return
        }
      }

      // If mTLS cert present but not enrolled, show info
      if (methods?.mtls && methods.mtls_status === 'present_not_enrolled') {
        showInfo(t('auth.certNotEnrolled'))
      }

      setStep('form')
    }).catch(() => {
      setStep('form')
    })
  }, [sessionChecked]) // eslint-disable-line react-hooks/exhaustive-deps

  // Retry a failed SSO provider load. The page is often reached by an
  // in-app redirect right after the session expired, e.g. when a laptop wakes
  // up before the network is back; without a retry the SSO buttons stay
  // missing until a full reload. Back off, and retry at once when the
  // browser goes online again or the tab becomes visible.
  useEffect(() => {
    if (!ssoLoadFailed) return
    let cancelled = false
    let inFlight = false
    let attempt = 0
    let timer = null

    const retry = () => {
      if (cancelled || inFlight) return
      inFlight = true
      clearTimeout(timer)
      authService.getSsoProviders()
        .then((data) => {
          if (cancelled) return
          const providers = toProviderList(data)
          setSsoProviders(providers)
          setSsoLoadFailed(false)
          // Restore the saved LDAP provider as the first load would have,
          // unless the user has started on something else meanwhile
          let lastUsername = ''
          try { lastUsername = localStorage.getItem(STORAGE_KEY) || '' } catch {}
          const ldapProvider = lastUsername ? savedLdapProvider(providers) : null
          if (ldapProvider && stepRef.current === 'form' && !lockedRef.current && !touched.current) {
            setSelectedLdapProvider(ldapProvider)
            setStep('ldap')
          }
        })
        .catch(() => {
          if (cancelled) return
          attempt += 1
          timer = setTimeout(retry, Math.min(SSO_RETRY_BASE_MS * 2 ** attempt, SSO_RETRY_MAX_MS))
        })
        .finally(() => { inFlight = false })
    }
    const onVisible = () => {
      if (document.visibilityState === 'visible') retry()
    }

    timer = setTimeout(retry, SSO_RETRY_BASE_MS)
    window.addEventListener('online', retry)
    document.addEventListener('visibilitychange', onVisible)
    return () => {
      cancelled = true
      clearTimeout(timer)
      window.removeEventListener('online', retry)
      document.removeEventListener('visibilitychange', onVisible)
    }
  }, [ssoLoadFailed])

  // SSO callback handling
  const [ssoCompleting, setSsoCompleting] = useState(false)
  useEffect(() => {
    const ssoComplete = window.location.pathname.includes('sso-complete')
    if (ssoComplete) {
      setLoading(true)
      setSsoCompleting(true)
      authService.verifySession()
        .then(async (data) => {
          const verifyData = data.data || data
          const who = verifyData?.user?.username
          await login(who || 'sso_user', null, verifyData)
          welcome(verifyData, who)
          finish(who)
        })
        .catch(() => {
          setFormError(t('auth.ssoError'))
          setLoading(false)
          setSsoCompleting(false)
          setStep('form')
        })
      return
    }

    const error = searchParams.get('error')
    if (error) {
      const errorMessages = {
        'provider_disabled': t('auth.ssoProviderDisabled'),
        'invalid_state': t('auth.ssoInvalidState'),
        'token_exchange_failed': t('auth.ssoTokenFailed'),
        'userinfo_failed': t('auth.ssoUserinfoFailed'),
        'no_username': t('auth.ssoNoUsername'),
        'user_creation_failed': t('auth.ssoUserCreationFailed'),
        'auto_create_disabled': t('auth.ssoAutoCreateDisabled'),
        'callback_error': t('auth.ssoCallbackError'),
        'account_disabled': t('auth.accountDisabled'),
        'saml_validation_failed': t('auth.samlValidationFailed'),
        'saml_login_expired': t('auth.samlLoginExpired'),
        'sso_username_conflict': t('auth.ssoUsernameConflict'),
        'sso_unmapped': t('auth.ssoUnmapped'),
        'sso_no_default_role': t('auth.ssoNoDefaultRole'),
        'sso_email_conflict': t('auth.ssoEmailConflict'),
        'saml_logout_rejected': t('auth.samlLogoutRejected'),
        'session_locked': t('auth.page.ssoSessionLocked'),
      }
      setFormError(errorMessages[error] || t('auth.ssoError'))
    }
  }, []) // eslint-disable-line react-hooks/exhaustive-deps

  // Nothing is focused when the page opens; the lock that just happened focuses the title and
  // is announced. Later steps start on their first field to fill.
  const shownStep = useRef('init')
  useEffect(() => {
    const opening = shownStep.current === 'init'
    shownStep.current = step
    if (step === 'init') return
    if (opening) {
      if (arrivedLocked.current) {
        titleRef.current?.focus()
        setAnnounce(t(lockedRef.current?.reason === 'manual' ? 'auth.page.lockedAnnounceManual' : 'auth.page.lockedAnnounce'))
      } else if (arrivedSignedOut.current) {
        titleRef.current?.focus()
        showSuccess(t('auth.page.signedOut'))
      }
      return
    }
    if (step !== '2fa') setUseBackupCode(false)
    if (step === '2fa') codeRef.current?.focus()
    else if (step === 'form' || step === 'ldap') {
      if (username && step === 'form') passwordRef.current?.focus()
      else usernameRef.current?.focus()
    }
  }, [step]) // eslint-disable-line react-hooks/exhaustive-deps

  // A field is focused once enabled again: focusing it while disabled would leave the focus on body
  useEffect(() => {
    if (!focusNext || loading) return
    ;({ username: usernameRef, password: passwordRef, code: codeRef })[focusNext]?.current?.focus()
    setFocusNext(null)
  }, [focusNext, loading])

  // ═══════════════════════════════════════════════════
  // AUTH METHOD HANDLERS (standalone, no cascading)
  // ═══════════════════════════════════════════════════

  // Empty fields are named beside their field, the first one gets the focus
  const missing = (fields) => {
    const errors = {}
    for (const [name, value, message] of fields) if (!value) errors[name] = message
    setFieldErrors(errors)
    const first = fields.find(([name]) => errors[name])
    if (first) {
      setFormError('')
      ;({ username: usernameRef, password: passwordRef, code: codeRef })[first[0]]?.current?.focus()
    }
    return Boolean(first)
  }

  const attemptWebAuthn = useCallback(async () => {
    if (missing([['username', username.trim(), t('auth.page.usernameMissing')]])) return
    clearMaintenance()
    setFormError('')
    setStatusMessage(t('auth.touchSecurityKey'))
    setLoading(true)
    try {
      const userData = await authMethodsService.authenticateWebAuthn(username)
      saveUsername(username)
      saveAuthMethod('webauthn')
      await login(username, null, userData)
      welcome(userData, username)
      finish(username)
    } catch (error) {
      setStatusMessage('')
      setLoading(false)
      // A security key is touched again by the user: no attempt is made for them
      if (noteRefusal(error, 'webauthn', false)) return
      // One message for every refusal, the browser's or the server's: its cause would tell whether the account
      // exists or holds a key. An outage (no answer, 5xx) keeps its own words.
      // A session locked in another tab is this browser's own state: it is named too.
      if (isLockedRefusal(error)) { setKeyError({ text: t('auth.page.lockedTitle') }); return }
      const down = error?.status === 0 || error?.status >= 500
      setKeyError(down && error.message ? { text: error.message } : { name: username.trim() })
    }
  }, [username, login, navigate, showSuccess, showInfo, t]) // eslint-disable-line react-hooks/exhaustive-deps

  // The button was off during the attempt, so the focus fell to the page: back to it, its refusal read under it
  useEffect(() => {
    if (keyError && document.activeElement === document.body) document.getElementById('login-key')?.focus()
  }, [keyError])

  // The server's 429: its Retry-After counted down on screen, the sign-in held until it ends
  const noteRateLimit = (error) => {
    if (error?.status !== 429) { setRateLimit(null); return false }
    const wait = Number.isFinite(error.retryAfter) && error.retryAfter > 0 ? Math.ceil(error.retryAfter) : null
    setRateLimit({ wait, left: wait })
    return true
  }

  useEffect(() => {
    if (!rateLimit?.left) return undefined
    const timer = setTimeout(() => setRateLimit(r => (r?.left ? { ...r, left: r.left - 1 } : r)), 1000)
    return () => clearTimeout(timer)
  }, [rateLimit])
  const waiting = Boolean(rateLimit?.left)

  const clearMaintenance = () => {
    maintenanceRetry.current = null
    outage.current = null
    setMaintenance(null)
  }

  // A 429 or a maintenance's 503 shown in the card (true); `again` names the attempt repeated, by
  // itself after the Retry-After when `auto`, or from the notice's button
  const noteRefusal = (error, again, auto = true) => {
    if (isMaintenanceRefusal(error)) {
      setRateLimit(null)
      setFormError('')
      maintenanceRetry.current = again
      outage.current = { restoring: isRestoreMaintenance(error), lost: 0 }
      setMaintenance({ restoring: isRestoreMaintenance(error), seconds: auto ? maintenanceRetrySeconds(error) : null })
      return true
    }
    // A node that restarts at the end of the maintenance gives no answer: still waited out, a while
    const kept = outage.current
    if (kept && auto && isNoAnswer(error) && kept.lost < NO_ANSWER_TRIES) {
      maintenanceRetry.current = again
      outage.current = { ...kept, lost: kept.lost + 1 }
      setMaintenance({ restoring: kept.restoring, seconds: NO_ANSWER_RETRY_S })
      return true
    }
    clearMaintenance()
    const limited = noteRateLimit(error)
    if (limited) setFormError('')
    return limited
  }

  // Never a second request while one is in flight; each attempt drops the one planned
  const retryNow = () => {
    if (loading) return
    const again = maintenanceRetry.current
    const kept = outage.current
    setMaintenance(m => (m ? { ...m, seconds: null } : m))
    if (!again) return
    latestAttempt.current[again]()
    // The attempt dropped the wait as any attempt does: this one belongs to it
    outage.current = kept
  }

  // The countdown of a planned attempt; one attempt at zero, which plans the next if refused again
  useEffect(() => {
    if (maintenance?.seconds == null) return undefined
    if (maintenance.seconds <= 0) {
      retryNow()
      return undefined
    }
    const timer = setTimeout(() => setMaintenance(m => (m?.seconds != null ? { ...m, seconds: m.seconds - 1 } : m)), 1000)
    return () => clearTimeout(timer)
  }, [maintenance, loading]) // eslint-disable-line react-hooks/exhaustive-deps

  // A refused attempt other than a 429 or a maintenance: the credentials refused (401) in the
  // page's own words, any other answer as the server words it
  const refuse = (error, again, refused, statuses = [401]) => {
    if (noteRefusal(error, again)) return
    setFormError(statuses.includes(error?.status) || !error?.message ? refused : error.message)
  }

  const handlePasswordLogin = async (e) => {
    e.preventDefault()
    if (waiting) return  // the server's wait first, as the disabled button says
    if (missing([
      ['username', username.trim(), t('auth.page.usernameMissing')],
      ['password', password, t('auth.page.passwordMissing')],
    ])) return

    // A locked LDAP account unlocks through its directory
    if (lockedRef.current?.method === 'ldap' && selectedLdapProvider) {
      handleLDAPLogin(NO_EVENT)
      return
    }

    clearMaintenance()
    setFormError('')
    setLoading(true)
    setStatusMessage(t('auth.signingIn'))

    try {
      const userData = await authMethodsService.loginPassword(username, password)
      if (userData.requires_2fa) {
        twoFactorFrom.current = 'password'
        setRateLimit(null)
        setStep('2fa')
        setTwoFactorMethods(userData.methods || ['totp'])
        setTotpCode('')
        setLoading(false)
        setStatusMessage('')
        return
      }
      saveUsername(username)
      saveAuthMethod('password')
      await login(username, password, userData)
      // #141: if 2FA enrolment is enforced, the session is established but
      // restricted; the ForceEnroll2FA overlay takes over after navigation.
      if (!userData.requires_2fa_enrollment) welcome(userData, username)
      finish(username)
    } catch (error) {
      // The server locked the session meanwhile: the password goes to its unlock
      const held = isLockedRefusal(error) && lockedRef.current
        ? await fetchServerLock(lockedRef.current.username).catch(() => null) : null
      if (held) {
        setServerLock(held)
        if (held.methods?.includes('password')) {
          await unlockWithPassword(password)
          return
        }
      }
      refuse(error, 'password', t('auth.page.refused'))
      if (!maintenanceRetry.current) setPassword('')  // kept while a maintenance is waited out
      setFocusNext('password')
    } finally {
      setLoading(false)
      setStatusMessage('')
    }
  }

  // ═══════════════════════════════════════════════════
  // UNLOCK: the server holds the session; its own account's factors lift the lock
  // ═══════════════════════════════════════════════════

  const unlocked = async (userData) => {
    const who = lockedRef.current?.username || username
    await login(who, null, userData)
    if (!userData.requires_2fa_enrollment) welcome(userData, who)
    finish(who)
  }

  // The session ended meanwhile (signed out elsewhere, gone from the store): the plain lock screen
  const lockLost = (error) => {
    if (error?.status !== 401 || isLockedRefusal(error) || error?.data?.type === 'about:blank') return false
    setServerLock(null)
    return true
  }

  const unlockWithPassword = async (secret) => {
    clearMaintenance()
    setFormError('')
    setLoading(true)
    setStatusMessage(t('auth.signingIn'))
    try {
      const userData = await authMethodsService.unlockPassword(secret)
      if (userData.requires_2fa) {
        twoFactorFrom.current = 'unlock'
        setRateLimit(null)
        setStep('2fa')
        setTwoFactorMethods(userData.methods || ['totp'])
        setTotpCode('')
        return
      }
      await unlocked(userData)
    } catch (error) {
      if (lockLost(error)) return
      refuse(error, 'unlockPassword', t('auth.page.unlockRefused'))
      if (!maintenanceRetry.current) setPassword('')
      setFocusNext('password')
    } finally {
      setLoading(false)
      setStatusMessage('')
    }
  }

  const handleUnlockPassword = (e) => {
    e.preventDefault()
    if (waiting) return  // the server's wait first, as the disabled button says
    if (missing([['password', password, t('auth.page.passwordMissing')]])) return
    return unlockWithPassword(password)
  }

  const handleUnlockCertificate = async () => {
    clearMaintenance()
    setFormError('')
    setLoading(true)
    try {
      await unlocked(await authMethodsService.unlockCertificate())
    } catch (error) {
      if (lockLost(error)) return
      refuse(error, 'unlockCertificate', t('auth.page.unlockCertificateRefused'))
    } finally {
      setLoading(false)
    }
  }

  const handleUnlockPasskey = async () => {
    clearMaintenance()
    setFormError('')
    setStatusMessage(t('auth.touchSecurityKey'))
    setLoading(true)
    try {
      await unlocked(await authMethodsService.unlockPasskey())
    } catch (error) {
      if (lockLost(error)) return
      if (noteRefusal(error, 'unlockPasskey', false)) return
      if (error.message?.includes('cancelled') || error.message?.includes('abort') || error.name === 'NotAllowedError') {
        showInfo(t('auth.securityKeyCancelled'))
      } else {
        setFormError(t('auth.page.unlockPasskeyRefused', { username: shortName((lockedRef.current?.username || username || '').trim()) }))
      }
    } finally {
      setLoading(false)
      setStatusMessage('')
    }
  }

  const handle2FAVerify = async (e) => {
    e.preventDefault()
    if (waiting) return  // the server's wait first, as the disabled button says
    const complete = useBackupCode ? isBackupCode(totpCode) : totpCode.length >= 6
    if (missing([['code', complete, t(useBackupCode ? 'auth.backupCodeRequired' : 'auth.totpCodeRequired')]])) return
    const code = useBackupCode ? formatBackupCode(totpCode) : totpCode

    clearMaintenance()
    setFormError('')
    setLoading(true)
    try {
      const unlocking = twoFactorFrom.current === 'unlock'
      const userData = unlocking ? await authMethodsService.unlock2FA(code) : await authMethodsService.login2FA(code)
      saveUsername(username)
      if (!unlocking) saveTwoFactorMethod()
      await login(username, password, userData)
      welcome(userData, username)
      finish(username)
    } catch (error) {
      // A malformed code (400) is refused like a wrong one
      refuse(error, 'totp', t('auth.invalidTotpCode'), [400, 401])
      if (!maintenanceRetry.current) setTotpCode('')
      setFocusNext('code')
    } finally {
      setLoading(false)
    }
  }

  const toggleBackupCode = () => {
    clearMaintenance()  // a pending retry would send the emptied field
    setUseBackupCode(!useBackupCode)
    setTotpCode('')
    setFormError('')
    setFieldErrors({})
    setFocusNext('code')
  }

  const handle2FAWebAuthn = async () => {
    clearMaintenance()
    setFormError('')
    setLoading(true)
    try {
      const unlocking = twoFactorFrom.current === 'unlock'
      const userData = unlocking ? await authMethodsService.unlock2FAWebAuthn() : await authMethodsService.login2FAWebAuthn()
      saveUsername(username)
      if (!unlocking) saveTwoFactorMethod()
      await login(username, password, userData)
      welcome(userData, username)
      finish(username)
    } catch (error) {
      if (noteRefusal(error, 'key2fa', false)) {
        // notice shown
      } else if (error.message?.includes('cancelled') || error.message?.includes('abort') || error.name === 'NotAllowedError') {
        showInfo(t('auth.twoFactorKeyCancelled'))
      } else {
        setFormError(t('auth.twoFactorKeyFailed'))
      }
    } finally {
      setLoading(false)
    }
  }

  const handleMTLSLogin = async () => {
    clearMaintenance()
    setFormError('')
    setLoading(true)
    try {
      const userData = await authMethodsService.loginMTLS()
      const who = userData?.user?.username || globalMethods?.mtls_user
      await login(who, null, userData)
      welcome(userData, who)
      finish(who)
    } catch (error) {
      refuse(error, 'mtls', t('auth.autoLoginFailed'))
    } finally {
      setLoading(false)
    }
  }

  // A retry runs the handler of the latest render, so it sends what the fields hold now
  latestAttempt.current = {
    password: () => handlePasswordLogin(NO_EVENT),
    totp: () => handle2FAVerify(NO_EVENT),
    ldap: () => handleLDAPLogin(NO_EVENT),
    webauthn: () => attemptWebAuthn(),
    key2fa: () => handle2FAWebAuthn(),
    mtls: () => handleMTLSLogin(),
    unlockPassword: () => handleUnlockPassword(NO_EVENT),
    unlockCertificate: () => handleUnlockCertificate(),
    unlockPasskey: () => handleUnlockPasskey(),
  }

  const handleSSOLogin = (provider) => {
    if (provider.provider_type === 'ldap') {
      clearMaintenance()
      setRateLimit(null)
      setSelectedLdapProvider(provider)
      setFieldErrors({})
      setFormError('')
      setStep('ldap')
    } else {
      // The server keeps the page with this login and hands it back on /login/sso-complete.
      const next = requested ? `?next=${encodeURIComponent(requested)}` : ''
      window.location.href = `/api/v2/sso/login/${provider.provider_type}${next}`
    }
  }

  const handleLDAPLogin = async (e) => {
    e.preventDefault()
    if (waiting) return  // the server's wait first, as the disabled button says
    if (missing([
      ['username', username.trim(), t('auth.page.usernameMissing')],
      ['password', password, t('auth.page.passwordMissing')],
    ])) return

    clearMaintenance()
    setFormError('')
    setLoading(true)
    setStatusMessage(t('auth.authenticating'))

    try {
      const data = await authService.ldapLogin(username, password, selectedLdapProvider?.id)
      const responseData = data.data || data
      // The provider enforces 2FA: the enrolled code is asked next.
      if (responseData.requires_2fa) {
        twoFactorFrom.current = 'ldap'
        setRateLimit(null)
        setStep('2fa')
        setTwoFactorMethods(responseData.methods || ['totp'])
        setTotpCode('')
        return
      }

      saveUsername(username)
      saveAuthMethod('ldap', selectedLdapProvider?.id)
      await login(username, null, responseData)
      welcome(responseData, username)
      finish(username)
    } catch (error) {
      refuse(error, 'ldap', t('auth.invalidCredentials'))
      if (!maintenanceRetry.current) setPassword('')
      setFocusNext('password')
    } finally {
      setLoading(false)
      setStatusMessage('')
    }
  }

  const handleBack = () => {
    clearMaintenance()
    setRateLimit(null)
    setFormError('')
    setFieldErrors({})
    setStep('form')
    setPassword('')
    setTotpCode('')
    setStatusMessage('')
    if (!lockedRef.current) {
      setSelectedLdapProvider(null)
      try { localStorage.removeItem(STORAGE_AUTH_METHOD_KEY) } catch {}
    }
  }

  // Back from the second factor to the door that asked for it
  const handleBackFrom2fa = () => {
    clearMaintenance()
    setRateLimit(null)
    setFormError('')
    setFieldErrors({})
    setTotpCode('')
    setStep(twoFactorFrom.current === 'ldap' && selectedLdapProvider && !lockedRef.current ? 'ldap' : 'form')
  }

  // The lock screen gives way to the sign-in form; the page asked for stays in ?next=. A session
  // the server holds locked is signed out first: no other account signs in over it.
  const handleSwitchAccount = () => {
    if (serverLock) {
      authService.logout?.().catch(() => {})
      setServerLock(null)
    }
    clearLock()
    setLocked(null)
    setUsername('')
    handleBack()
    setSelectedLdapProvider(null)
    setFocusNext('username')
  }

  // ═══════════════════════════════════════════════════
  // RENDER
  // ═══════════════════════════════════════════════════

  // Show nothing while AuthContext is checking session (App.jsx shows PageLoader)
  if (!sessionChecked || step === 'init') {
    return null
  }

  const keySupported = authMethodsService.isWebAuthnSupported()
  const redirectProviders = ssoProviders.filter(p => p.provider_type !== 'ldap')
  const ldapProviders = ssoProviders.filter(p => p.provider_type === 'ldap')
  const mtlsReady = globalMethods?.mtls && globalMethods.mtls_status === 'enrolled'
  const keyOffered = keySupported && globalMethods?.webauthn !== false
  const lockedVia = locked?.method || ''
  // An SSO account has no password here: its lock screen offers the provider only
  const ssoOnly = Boolean(locked) && lockedVia === 'sso' && redirectProviders.length > 0

  // The mockup's `.btn.auth-alt`: icon, then the door and its detail on two lines
  const alt = (key, icon, label, detail, onClick, describedById) => (
    <button key={key} type="button" className="btn auth-alt" id={`login-${key}`} onClick={onClick} disabled={loading} aria-describedby={describedById}>
      <Icon name={icon} />
      <span>{label}<small>{detail}</small></span>
    </button>
  )
  const keyAccount = shortName(username.trim())
  const keyDetail = keyAccount ? t('auth.page.keyDetail', { username: keyAccount }) : t('auth.page.keyDetailEmpty')
  // The refusal's live region is always there, empty and hidden until there is one, as #login-error
  const keyButton = (
    <Fragment key="key">
      {alt('key', 'chip', t('auth.page.keyButton'),
        loading && statusMessage === t('auth.touchSecurityKey') ? statusMessage : keyDetail, () => attemptWebAuthn(), keyError ? 'login-key-error' : undefined)}
      <div className="form-error" id="login-key-error" aria-live="assertive" aria-atomic="true">
        {keyError ? <><Icon name="warning" /><span>{keyError.text || t('auth.page.keyRefused', { username: shortName(keyError.name) })}</span></> : null}
      </div>
    </Fragment>
  )
  const mtlsButton = alt('mtls', 'key', t('auth.page.mtlsButton'), t('auth.page.mtlsDetail', { username: globalMethods?.mtls_user || '' }), handleMTLSLogin)
  const ssoButtons = redirectProviders.map(p => alt(`sso-${p.id}`, 'users',
    locked ? t('auth.page.resumeSso') : t('auth.page.ssoButton'),
    `${providerName(p)} · ${PROTOCOLS[p.provider_type] || p.provider_type}`,
    () => handleSSOLogin(p)))
  const ldapButtons = ldapProviders.map(p => alt(`ldap-${p.id}`, 'server', t('auth.page.ldapButton'),
    `${providerName(p)} · LDAP`, () => handleSSOLogin(p)))

  const held = locked && serverLock
  const heldMethods = held ? serverLock.methods || [] : []
  const unlockCertButton = alt('unlock-cert', 'key', t('auth.page.unlockCertificate'), t('auth.page.unlockCertificateDetail'), handleUnlockCertificate)
  const unlockKeyButton = alt('unlock-key', 'chip', t('auth.page.unlockPasskey'),
    loading && statusMessage === t('auth.touchSecurityKey') ? statusMessage : t('auth.page.unlockPasskeyDetail', { username: keyAccount }), handleUnlockPasskey)

  let alternatives
  if (held) {
    alternatives = [
      ...(heldMethods.includes('certificate') ? [unlockCertButton] : []),
      ...(heldMethods.includes('passkey') && keySupported ? [unlockKeyButton] : []),
    ]
  } else if (locked) {
    alternatives = [
      ...(lockedVia === 'sso' ? ssoButtons : []),
      ...((lockedVia === 'mtls' || lockedVia === 'certificate') && mtlsReady ? [mtlsButton] : []),
      ...(lockedVia === 'webauthn' && keyOffered ? [keyButton] : []),
    ]
  } else {
    alternatives = preferKey && keyOffered
      ? [keyButton, ...ssoButtons, ...ldapButtons, ...(mtlsReady ? [mtlsButton] : [])]
      : [...ssoButtons, ...ldapButtons, ...(mtlsReady ? [mtlsButton] : []), ...(keyOffered ? [keyButton] : [])]
  }

  // The mockup's #login-error: always there (a live region), empty and hidden until an attempt is refused
  const errorText = !rateLimit ? formError
    : rateLimit.wait == null ? t('auth.page.tooManyNoDelay')
      : rateLimit.left ? t('auth.page.tooManyWait', { count: rateLimit.wait }) : t('auth.page.canRetry')
  const errorBlock = (
    <div className="form-error" id="login-error" role="alert">
      {/* The end of a countdown is the sentence alone, as in the design */}
      {errorText ? <>{!(rateLimit?.wait != null && !rateLimit.left) && <Icon name="warning" />}<span>{errorText}</span></> : null}
    </div>
  )
  const waitLine = waiting && <p className="auth-wait" id="login-wait">{t('auth.page.retryIn', { seconds: rateLimit.left })}</p>

  // A maintenance in the mockup's warning notice; its retry a text link inside, as the draft note's
  const maintenanceBlock = maintenance && (
    <div className="notice warn" role="status">
      <Icon name="clock" />
      <span>
        {maintenance.restoring ? t('auth.maintenanceRestoring') : t('auth.maintenanceActive')}
        {maintenance.seconds != null && <> {t('auth.maintenanceRetryIn', { seconds: maintenance.seconds })}</>}
        {' '}<button type="button" className="text-link" onClick={retryNow} disabled={loading}>{t('auth.retryNow')}</button>
      </span>
    </div>
  )

  const passwordField = (
    <AuthField id="login-pass" label={t('auth.page.password')} error={fieldErrors.password}>
      <div className="password-wrap">
        <input
          ref={passwordRef}
          id="login-pass"
          name="password"
          type={reveal ? 'text' : 'password'}
          autoComplete="current-password"
          value={password}
          onChange={(e) => { touched.current = true; setPassword(e.target.value); if (fieldErrors.password) setFieldErrors(f => ({ ...f, password: undefined })) }}
          disabled={loading}
          aria-invalid={fieldErrors.password ? 'true' : undefined}
          aria-describedby={describedBy('login-pass', fieldErrors.password)}
        />
        {/* One label, the state in aria-pressed, as in the design */}
        <button
          type="button"
          className="icon-btn quiet"
          id="login-reveal"
          aria-pressed={reveal}
          aria-label={t('auth.page.showPassword')}
          onClick={() => setReveal(r => !r)}
        >
          <Icon name={reveal ? 'hide' : 'eye'} />
        </button>
      </div>
    </AuthField>
  )

  const usernameField = (
    <AuthField id="login-user" label={t('auth.page.username')} error={fieldErrors.username}>
      <input
        ref={usernameRef}
        id="login-user"
        name="username"
        autoComplete="username"
        autoCapitalize="none"
        spellCheck={false}
        value={username}
        readOnly={Boolean(locked)}
        onChange={(e) => { if (locked) return; touched.current = true; setUsername(e.target.value); if (fieldErrors.username) setFieldErrors(f => ({ ...f, username: undefined })) }}
        disabled={loading && !locked}
        aria-invalid={fieldErrors.username ? 'true' : undefined}
        aria-describedby={describedBy('login-user', fieldErrors.username)}
      />
    </AuthField>
  )

  const signInForm = (onSubmit, submitLabel, submitIcon) => (
    <form className="auth-form" id="login-form" onSubmit={onSubmit} noValidate aria-busy={loading || undefined}>
      {usernameField}
      {passwordField}
      {errorBlock}
      {waitLine}
      <button type="submit" className="btn primary auth-submit" id="login-submit" disabled={loading || waiting}>
        <Icon name={submitIcon} />{submitLabel}
      </button>
    </form>
  )

  const lockedCard = locked && (
    <p className="auth-user">
      <span className="avatar" aria-hidden="true">{initialsOf(locked.name || locked.username)}</span>
      <span>
        <strong>{locked.name || locked.username}</strong>
        <span>{locked.role ? `${roleLabel(t, locked.role)} · ` : ''}<span className="mono">{locked.username}</span></span>
      </span>
    </p>
  )

  const title = locked ? t('auth.page.lockedTitle') : step === '2fa' ? t('auth.twoFactorTitle') : t('auth.page.signInTitle')
  let lead = held ? t(locked.reason === 'manual' ? 'auth.page.lockedLeadManualHeld' : 'auth.page.lockedLeadHeld')
    : locked ? t(locked.reason === 'manual' ? 'auth.page.lockedLeadManual' : 'auth.page.lockedLead') : t('auth.page.lead')
  let body

  if (ssoCompleting) {
    body = <p className="auth-wait" role="status">{t('auth.signingIn')}</p>
  } else if (step === '2fa') {
    lead = twoFactorMethods.includes('totp') ? t(useBackupCode ? 'auth.backupCodeDescription' : 'auth.twoFactorDescription') : t('auth.twoFactorKeyDescription')
    const keyAsAlt = twoFactorMethods.includes('totp')
    body = (
      <>
        {lockedCard}
        {maintenanceBlock}
        {twoFactorMethods.includes('totp') && (
          <form className="auth-form" id="login-form" onSubmit={handle2FAVerify} noValidate aria-busy={loading || undefined}>
            <AuthField id="login-code" label={t(useBackupCode ? 'auth.backupCode' : 'auth.totpCode')} error={fieldErrors.code}>
              <input
                ref={codeRef}
                id="login-code"
                name="code"
                inputMode={useBackupCode ? 'text' : 'numeric'}
                pattern={useBackupCode ? undefined : '[0-9]*'}
                maxLength={useBackupCode ? undefined : 8}
                autoComplete={useBackupCode ? 'off' : 'one-time-code'}
                autoCapitalize={useBackupCode ? 'characters' : undefined}
                spellCheck={false}
                placeholder={useBackupCode ? 'XXXX-XXXX-XXXX-XXXX' : '000000'}
                value={totpCode}
                onChange={(e) => {
                  setTotpCode(useBackupCode ? e.target.value : e.target.value.replace(/\D/g, ''))
                  if (fieldErrors.code) setFieldErrors({})
                }}
                disabled={loading}
                aria-invalid={fieldErrors.code ? 'true' : undefined}
                aria-describedby={describedBy('login-code', fieldErrors.code)}
              />
            </AuthField>
            {errorBlock}
            {waitLine}
            <button type="submit" className="btn primary auth-submit" id="login-submit" disabled={loading || waiting}>
              <Icon name="right" />{t('auth.verify')}
            </button>
            <button type="button" className="text-link auth-switch" onClick={toggleBackupCode} disabled={loading}>
              {t(useBackupCode ? 'auth.useTotpCode' : 'auth.useBackupCode')}
            </button>
          </form>
        )}
        {!twoFactorMethods.includes('totp') && errorBlock}
        {twoFactorMethods.includes('webauthn') && keySupported && (
          <>
            {keyAsAlt && <p className="auth-sep"><span>{t('auth.page.or')}</span></p>}
            <button type="button" className={keyAsAlt ? 'btn auth-alt' : 'btn primary auth-submit'} id="login-key2fa"
              onClick={handle2FAWebAuthn} disabled={loading}>
              <Icon name="chip" />
              <span>{t('auth.twoFactorUseSecurityKey')}</span>
            </button>
          </>
        )}
        <button type="button" className="text-link auth-switch" onClick={handleBackFrom2fa} disabled={loading}>{t('common.back')}</button>
      </>
    )
  } else if (step === 'ldap' && selectedLdapProvider) {
    body = (
      <>
        <p className="auth-user">
          <span className="avatar" aria-hidden="true"><Icon name="server" /></span>
          <span>
            <strong>{providerName(selectedLdapProvider)}</strong>
            <span>{t('auth.signingInWith')} LDAP</span>
          </span>
        </p>
        {maintenanceBlock}
        {signInForm(handleLDAPLogin, t('auth.page.submit'), 'right')}
        <button type="button" className="text-link auth-switch" onClick={handleBack} disabled={loading}>{t('common.back')}</button>
      </>
    )
  } else if (held) {
    const withPassword = heldMethods.includes('password')
    body = (
      <>
        {lockedCard}
        {maintenanceBlock}
        {withPassword ? signInForm(handleUnlockPassword, t('auth.page.unlock'), 'lock') : errorBlock}
        {!withPassword && waitLine}
        {withPassword && alternatives.length > 0 && <p className="auth-sep"><span>{t('auth.page.or')}</span></p>}
        {alternatives}
        {!withPassword && alternatives.length === 0 && <p className="auth-wait" id="login-no-unlock">{t('auth.page.noUnlockMethod')}</p>}
        <button type="button" className="text-link auth-switch" onClick={handleSwitchAccount}>{t('auth.page.switchAccount')}</button>
      </>
    )
  } else {
    body = (
      <>
        {lockedCard}
        {maintenanceBlock}
        {ssoOnly ? errorBlock : signInForm(handlePasswordLogin, locked ? t('auth.page.unlock') : t('auth.page.submit'), locked ? 'lock' : 'right')}
        {alternatives.length > 0 && !ssoOnly && <p className="auth-sep"><span>{t('auth.page.or')}</span></p>}
        {alternatives}
        {locked
          ? <button type="button" className="text-link auth-switch" onClick={handleSwitchAccount}>{t('auth.page.switchAccount')}</button>
          : emailConfigured && <Link to="/forgot-password" className="text-link auth-switch">{t('auth.forgotPassword')}</Link>}
      </>
    )
  }

  return (
    <AuthFrame ref={titleRef} title={title} lead={lead}>
      {body}
      <p className="sr-only" aria-live="polite">{announce}</p>
      {/* The attempt under way is said, not shown: the card keeps its size while the request runs */}
      <p className="sr-only" id="login-progress" aria-live="polite">{loading && statusMessage !== t('auth.touchSecurityKey') ? statusMessage : ''}</p>
    </AuthFrame>
  )
}
