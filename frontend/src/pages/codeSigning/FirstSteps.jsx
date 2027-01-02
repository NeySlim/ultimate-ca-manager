/** What is missing before a CI can sign: a certificate, the timestamp service, a profile, each with its link. */
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Btn, Icon, SkeletonPanel } from '../../components/atelier'
import { ISSUE_STATE } from '../../lib/codeSigning'
import { tsaService } from '../../services'
import { useSigningCertificates } from './useSigningCertificates'

/** done, todo, or unknown when the service could not be read (read:settings is another right); null while it is. */
function useTimestampState() {
  const [state, setState] = useState(null)
  useEffect(() => {
    let live = true
    tsaService.getConfig()
      .then(({ data }) => { if (live) setState(data?.enabled && data.signer?.configured ? 'done' : 'todo') })
      .catch(() => { if (live) setState('unknown') })
    return () => { live = false }
  }, [])
  return state
}

const BADGES = { done: ['good', 'check', 'shell.setup.stateDone'], todo: ['warn', 'clock', 'shell.setup.stateTodo'], unknown: ['muted', 'help', 'overview.tiles.state.unknown'] }

export default function FirstSteps({ onCreate }) {
  const { t } = useTranslation()
  const { certificates, partial, failure } = useSigningCertificates()
  const timestamp = useTimestampState()
  if ((certificates === null && !failure) || timestamp === null) return <SkeletonPanel label={t('common.loading')} />
  const steps = [
    { id: 'certificate', state: certificates?.length ? 'done' : failure || partial ? 'unknown' : 'todo', to: '/certificates', form: ISSUE_STATE },
    { id: 'timestamp', state: timestamp, to: timestamp === 'unknown' ? null : '/tsa-config?tab=config' },
    { id: 'profile', state: 'todo', onClick: onCreate },
  ]
  const next = steps.find((s) => s.state === 'todo')
  return (
    <section className="panel setup-wizard" id="code-signing-steps" aria-labelledby="code-signing-steps-title">
      <header className="setup-head">
        <div>
          <h2 id="code-signing-steps-title">{t('codeSigning.steps.title')}</h2>
          <p>{t('codeSigning.steps.intro')}</p>
        </div>
      </header>
      <ol className="setup-steps">
        {steps.map((s, i) => {
          const done = s.state === 'done'
          const [tone, icon, label] = BADGES[s.state]
          return <li key={s.id} className={`setup-step ${done ? 'done' : 'todo'}`} id={`code-signing-step-${s.id}`} aria-current={s === next ? 'step' : undefined}>
            <span className="setup-num" role="img" aria-label={t('codeSigning.steps.number', { number: i + 1 })}>{done ? <Icon name="check" /> : i + 1}</span>
            <div className="setup-text">
              <h3>{t(`codeSigning.steps.${s.id}.title`)}</h3>
              <p>{t(`codeSigning.steps.${s.id}.text`)}</p>
            </div>
            <span className={`badge ${tone} setup-state`}><Icon name={icon} />{t(label)}</span>
            {!done && (s.to || s.onClick) && <Btn tone={s === next ? 'primary' : undefined} write id={`code-signing-go-${s.id}`} to={s.to} state={s.form} onClick={s.onClick}>
              {t(`codeSigning.steps.${s.id}.action`)}</Btn>}
          </li>
        })}
      </ol>
    </section>
  )
}
