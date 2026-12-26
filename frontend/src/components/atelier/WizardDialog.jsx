/**
 * The frame of an assistant in steps (the ACME proxy setup first): the step bar, the step title,
 * its introduction, the notes carried from the step before, the problem at the head of the step,
 * the body and the foot (Fermer, Précédent, then Suivant or Terminer). `useWizardRun` runs one call at a time.
 */
import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { AtelierDialog } from './AtelierDialog'
import { Steps } from './Steps'
import { Btn } from './Btn'
import { Notice } from './Form'

/** `run(work)`: one call at a time (a ref, so a double click in one frame is refused too); its refusal lands in `error`. */
export function useWizardRun() {
  const { t } = useTranslation()
  const [busy, setBusy] = useState(false)
  const busyRef = useRef(false)
  const [error, setError] = useState('')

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

  // A call in flight keeps the dialog open: closing then would leave its answer nowhere
  const requestClose = (onClose) => { if (!busyRef.current) onClose?.() }

  return { busy, busyRef, error, setError, run, requestClose }
}

// The tones a step's carried notes take: `info` is the plain notice
const CARRIED_TONES = { warn: 'warn', success: 'success', info: undefined }

const sameKeys = (a, b) => !!a && a.length === b.length && a.every((k, i) => Object.is(k, b[i]))

/**
 * `steps`: the step labels; `onGo(i)` back to a step done, refused during a call. The problem zone shows
 * while `error` or `problem` is set, and comes into view focused whenever `error` or one of `problemKeys` changes.
 * `finishWrite` marks Terminer a write (as Suivant is); `finishDisabled` holds it as `nextDisabled` holds Suivant;
 * `nextAct`, `finishAct`: what the button writes (atelier.wizard.act.*); Suivant alone only moves on, it is no write;
 * `carriedTone`: warn (default), success or info; `subtitle`: the object the assistant works on, under the title.
 */
export function WizardDialog({
  title, subtitle, testId, steps, step, progressLabel, busy = false, onGo, onClose,
  titleId, intro, carried, error, errorId, problem, problemKeys = [], problemTestId,
  keptNote = true, onPrevious, onNext, onFinish, nextId, finishId, nextDisabled = false, finishWrite = false, finishDisabled = false,
  carriedTone = 'warn', nextAct, finishAct, children,
}) {
  const { t } = useTranslation()
  const last = step >= steps.length - 1

  const titleRef = useRef(null)
  const mounted = useRef(false)
  useEffect(() => {
    if (mounted.current) titleRef.current?.focus()
    mounted.current = true
  }, [step])

  // React's own dependency rule, on a list whose length the caller chooses
  const problemRef = useRef(null)
  const seen = useRef(null)
  const keys = [error, ...problemKeys]
  useEffect(() => {
    if (sameKeys(seen.current, keys)) return
    seen.current = keys
    const box = problemRef.current
    if (!box) return
    box.scrollIntoView?.({ block: 'nearest' })
    box.focus({ preventScroll: true })
  })

  return (
    <AtelierDialog title={title} subtitle={subtitle} size="wide" onClose={onClose} testId={testId}>
      <Steps steps={steps.map((label, i) => ({ id: i, label }))} current={step} label={progressLabel}
        onGo={busy ? undefined : onGo} />
      <h3 className="section-title" id={titleId} tabIndex={-1} ref={titleRef}>{steps[step]}</h3>
      {intro && <p className="small muted wizard-intro">{intro}</p>}
      {carried && <Notice tone={Object.hasOwn(CARRIED_TONES, carriedTone) ? CARRIED_TONES[carriedTone] : 'warn'} role="status">{carried}</Notice>}
      {(error || problem) && (
        <div className="wizard-problem" ref={problemRef} tabIndex={-1} data-testid={problemTestId}>
          {error && <Notice tone="bad" role="alert" id={errorId}>{error}</Notice>}
          {problem}
        </div>
      )}
      {children}
      <div className="modal-actions">
        {keptNote && <small className="muted" style={{ marginRight: 'auto' }}>{keptNote === true ? t('atelier.wizard.keptNote') : keptNote}</small>}
        <button type="button" className="btn" data-action="close-modal" onClick={onClose} disabled={busy || undefined}>{t('atelier.wizard.close')}</button>
        {step > 0 && <Btn icon="left" onClick={onPrevious} disabled={busy || undefined}>{t('atelier.wizard.previous')}</Btn>}
        {!last
          ? <Btn tone="primary" write={!!nextAct} icon="right" id={nextId} onClick={onNext} disabled={busy || nextDisabled || undefined} aria-busy={busy || undefined}>{t(nextAct ? `atelier.wizard.act.${nextAct}` : 'atelier.wizard.next')}</Btn>
          : <Btn tone="primary" write={finishWrite} icon="check" id={finishId} onClick={onFinish} disabled={busy || finishDisabled || undefined} aria-busy={busy || undefined}>{t(finishAct ? `atelier.wizard.act.${finishAct}` : 'atelier.wizard.finish')}</Btn>}
      </div>
    </AtelierDialog>
  )
}

export default WizardDialog
