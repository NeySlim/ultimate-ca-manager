/** What is missing before a CI can sign: a certificate, the timestamp service, a profile, each with its link. */
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Btn, Icon, SkeletonPanel } from '../../components/atelier'
import { ISSUE_STATE } from '../../lib/codeSigning'
import { tsaService } from '../../services'
import { useSigningCertificates } from './useSigningCertificates'

function useTimestampReady() {
  const [ready, setReady] = useState(null)
  useEffect(() => {
    let live = true
    tsaService.getConfig()
      .then(({ data }) => { if (live) setReady(!!(data?.enabled && data.signer?.configured)) })
      .catch(() => { if (live) setReady(false) })
    return () => { live = false }
  }, [])
  return ready
}

export default function FirstSteps({ onCreate }) {
  const { t } = useTranslation()
  const { certificates, failure } = useSigningCertificates()
  const timestamp = useTimestampReady()
  if ((certificates === null && !failure) || timestamp === null) return <SkeletonPanel label={t('common.loading')} />
  const steps = [
    { id: 'certificate', done: certificates?.length > 0, to: '/certificates', state: ISSUE_STATE },
    { id: 'timestamp', done: timestamp, to: '/tsa-config?tab=config' },
    { id: 'profile', done: false, onClick: onCreate },
  ]
  const next = steps.find((s) => !s.done)
  return (
    <section className="panel setup-wizard" id="code-signing-steps" aria-labelledby="code-signing-steps-title">
      <header className="setup-head">
        <div>
          <h2 id="code-signing-steps-title">{t('codeSigning.steps.title')}</h2>
          <p>{t('codeSigning.steps.intro')}</p>
        </div>
      </header>
      <ol className="setup-steps">
        {steps.map((s, i) => (
          <li key={s.id} className={`setup-step ${s.done ? 'done' : 'todo'}`} id={`code-signing-step-${s.id}`} aria-current={s === next ? 'step' : undefined}>
            <span className="setup-num" role="img" aria-label={t('codeSigning.steps.number', { number: i + 1 })}>{s.done ? <Icon name="check" /> : i + 1}</span>
            <div className="setup-text">
              <h3>{t(`codeSigning.steps.${s.id}.title`)}</h3>
              <p>{t(`codeSigning.steps.${s.id}.text`)}</p>
            </div>
            <span className={`badge ${s.done ? 'good' : 'warn'} setup-state`}>
              <Icon name={s.done ? 'check' : 'clock'} />{t(s.done ? 'shell.setup.stateDone' : 'shell.setup.stateTodo')}
            </span>
            {!s.done && <Btn tone={s === next ? 'primary' : undefined} write id={`code-signing-go-${s.id}`} to={s.to} state={s.state} onClick={s.onClick}>
              {t(`codeSigning.steps.${s.id}.action`)}</Btn>}
          </li>
        ))}
      </ol>
    </section>
  )
}
