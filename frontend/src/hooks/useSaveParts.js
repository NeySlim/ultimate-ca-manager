/**
 * One form, several routes: each part of a section saves by its own route and keeps its own draft.
 * part: { changed: [field keys], check?() -> { field: message }, save() -> { ok, message, after? }, reset() }; `after()` tells
 * what a save that went through left to say, once its success is said.
 * A part registers through the form's context; its latest closures are the ones a save calls.
 */
import { createContext, useCallback, useContext, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'

const NO_FORM = { api: null, errors: {} }
export const SaveFormContext = createContext(NO_FORM)

const sameList = (a, b) => a.length === b.length && a.every((v, i) => v === b[i])

/** The form's state: what changed, the fields refused, the reason of the last refusal, save and reset. */
export function useSaveFormState({ fallbackMessage }) {
  const parts = useRef(new Map())
  const [changed, setChanged] = useState([])
  const [errors, setErrors] = useState({})
  const [refusal, setRefusal] = useState(null)
  const [saving, setSaving] = useState(false)
  const left = useRef([])

  const api = useMemo(() => {
    const read = () => {
      const now = [...parts.current.values()].flatMap((p) => p.changed)
      setChanged((prev) => (sameList(prev, now) ? prev : now))
    }
    return {
      set(key, part) { parts.current.set(key, part); read() },
      remove(key) { if (parts.current.delete(key)) read() },
      clearError: (key) => setErrors((prev) => {
        if (!(key in prev)) return prev
        const { [key]: _gone, ...rest } = prev
        return rest
      }),
    }
  }, [])

  // Resolves 'saved', 'invalid' (nothing sent) or 'refused' (a route said no: its draft is kept)
  const save = useSharedRun(async () => {
    const pending = [...parts.current.values()].filter((p) => p.changed.length)
    left.current = []
    if (!pending.length) return 'saved'
    const problems = Object.assign({}, ...pending.map((p) => p.check?.()))
    setErrors(problems)
    if (Object.keys(problems).length) return 'invalid'
    setSaving(true)
    const refused = []
    try {
      for (const part of pending) {
        const result = await part.save()
        if (!result?.ok) refused.push(result?.message || fallbackMessage)
        else if (result.after) left.current.push(result.after)
      }
    } finally {
      setSaving(false)
    }
    setRefusal(refused.length ? [...new Set(refused)].join(' ') : null)
    return refused.length ? 'refused' : 'saved'
  })
  const reset = () => {
    for (const part of parts.current.values()) if (part.changed.length) part.reset()
    setErrors({})
    setRefusal(null)
  }
  const context = useMemo(() => ({ api, errors }), [api, errors])
  // Read from the parts themselves, not from their last count
  const pending = () => [...parts.current.values()].some((part) => part.changed.length > 0)
  const tellAfter = () => left.current.forEach((tell) => tell())
  return { context, changed, errors, refusal: changed.length ? refusal : null, saving, save, tellAfter, reset, pending }
}

/** Registers a part of the form around; outside a form the part is simply not counted. */
export function useSavePart(key, part) {
  const { api } = useContext(SaveFormContext)
  // Before the paint: the bar and the guard come with the change itself, never a frame after it
  useLayoutEffect(() => { api?.set(key, part) })
  useLayoutEffect(() => () => api?.remove(key), [api, key])
}

/** The fields the last save refused, by key, and how a change of one clears its mark. */
export function useFieldErrors() {
  const { api, errors } = useContext(SaveFormContext)
  return { errors, clearError: api?.clearError ?? (() => {}) }
}

/** The keys whose draft differs from what was loaded. */
export function changedKeys(draft, saved, keys) {
  const norm = (v) => (v === undefined || v === null ? '' : typeof v === 'object' ? JSON.stringify(v) : String(v))
  return keys.filter((k) => norm(draft?.[k]) !== norm(saved?.[k]))
}

/** Of the body a form makes, what differs from the body of the values it read: all a save sends. */
export function changedBody(body, saved) {
  return Object.fromEntries(changedKeys(body, saved, Object.keys(body)).map((k) => [k, body[k]]))
}

/** After a save of `sent`, which the server now holds as `stored`: a value changed meanwhile is kept, still to save. */
export const keepNewer = (now, sent, stored = {}) => ({ ...stored, ...Object.fromEntries(Object.entries(now).filter(([k, v]) => v !== sent[k])) })

/**
 * The values changed in a form over what the page last read (`read`), by field. `written`: what was saved since that
 * reading, known to be stored even when the page cannot be read again; the next reading replaces it.
 */
export function useEdits(read) {
  const [edits, setEdits] = useState({})
  const [stored, setStored] = useState({ read, values: {} })
  const latest = useRef(read)
  latest.current = read
  const settle = (sent) => {
    const over = latest.current
    setStored((s) => ({ read: over, values: { ...(s.read === over && s.values), ...sent } }))
    setEdits((now) => keepNewer(now, sent))
  }
  return { edits, setEdits, written: stored.read === read ? stored.values : {}, settle }
}

/** `fn`, one run at a time: a call made meanwhile hears how the run under way ends. */
export function useSharedRun(fn) {
  const latest = useRef(fn)
  latest.current = fn
  const running = useRef(null)
  return useCallback(() => {
    running.current ||= Promise.resolve(latest.current()).finally(() => { running.current = null })
    return running.current
  }, [])
}

/** While `active`, a reload or a close of the tab asks the browser first. */
export function useUnloadGuard(active) {
  useEffect(() => {
    if (!active) return undefined
    const onBeforeUnload = (e) => {
      e.preventDefault()
      e.returnValue = ''
    }
    window.addEventListener('beforeunload', onBeforeUnload)
    return () => window.removeEventListener('beforeunload', onBeforeUnload)
  }, [active])
}
