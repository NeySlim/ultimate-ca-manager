/**
 * The challenge of the default SCEP address, kept per authority: its state, the secret read only on demand
 * (each reading is audited), and its generation. Shown in the default profile and beside the CA the settings choose.
 */
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Btn, CodeValue, Facts, Pill, RowAction } from '../../components/atelier'
import { fact } from '../../components/atelier/facts'
import { useNotification } from '../../contexts'
import { useClipboard, usePermission } from '../../hooks'
import { compactRun } from '../../lib/relativeTime'
import { extractData } from '../../lib/utils'
import { scepService } from '../../services'
import { dateTimeOf } from '../admin/adminDates'

const NONE = []
const stateOf = (c) => (c.expired ? ['scep.challengeExpired', 'bad'] : c.configured ? ['scep.challengeSet', 'good'] : ['scep.noChallengeSet', 'muted'])

/** `lead`: the facts its panel shows before it, in the same list. */
export default function CaChallenge({ caId, onChanged, lead = NONE }) {
  const { t, i18n } = useTranslation()
  const locale = i18n?.language || 'en'
  const { showSuccess, showError, showConfirm } = useNotification()
  const { hasPermission } = usePermission()
  const { copy } = useClipboard()
  const writable = hasPermission('write:scep')
  const [challenge, setChallenge] = useState(null)
  const [secret, setSecret] = useState(null)
  const failed = (error, key = 'messages.errors.loadFailed.scep') => showError(error.message || t(key))

  const load = () => scepService.getChallengeStates()
    .then((res) => setChallenge((extractData(res) || []).find((s) => s.ca_id === caId) || { configured: false })).catch((error) => failed(error))
  useEffect(() => { setSecret(null); setChallenge(null); load() }, [caId]) // eslint-disable-line react-hooks/exhaustive-deps

  const read = async () => {
    if (secret) return secret
    try {
      const res = await scepService.getChallenge(caId)
      return res.data?.challenge || res.challenge || null
    } catch (error) {
      failed(error)
      return null
    }
  }
  const show = async () => setSecret(await read())
  const copyIt = async () => {
    const value = await read()
    if (value && await copy(value)) showSuccess(t('common.copied'))
  }
  const regenerateCaChallenge = async () => {
    // Every device already provisioned with the old challenge stops enrolling
    const confirmed = !challenge.configured || await showConfirm(t('scep.confirmRegenerateChallenge'), {
      title: t('scep.regenerate'), confirmText: t('scep.regenerate'), variant: 'danger',
    })
    if (!confirmed) return
    try {
      const res = await scepService.regenerateChallenge(caId)
      setSecret(res?.data?.challenge || res?.challenge || null)
      showSuccess(t('scep.challengeRegenerated'))
      load()
      onChanged?.()
    } catch (error) {
      failed(error, 'messages.errors.updateFailed.generic')
    }
  }

  if (!challenge) return <p className="small muted">{t('common.loading')}</p>
  const [state, tone] = stateOf(challenge)
  return (
    <>
      <Facts items={[
        ...lead,
        { label: t('scep.challenge'), value: <Pill label={t(state)} tone={tone} /> },
        challenge.configured && { label: t('scep.challengeGenerated'), ...(challenge.generated_at
          ? { value: dateTimeOf(challenge.generated_at, locale), sub: compactRun(challenge.generated_at, t) }
          : { absent: t('scep.challengeAgeUnknown') }) },
        challenge.expires_at && fact(t('scep.challengeExpires'), dateTimeOf(challenge.expires_at, locale)),
        challenge.configured && writable && {
          // A revealed challenge is a token with no break in it: `long`, so it wraps in its panel
          label: t('scep.challengeValue'), long: !!secret,
          value: secret ? <CodeValue value={secret} label={t('scep.challenge')} /> : <span className="mono muted" aria-label={t('scep.challengeHidden')}>••••••••••••</span>,
          action: <>
            {secret
              ? <RowAction id="scep-ca-hide" onClick={() => setSecret(null)}>{t('scep.challengeHide')}</RowAction>
              : <RowAction id="scep-ca-show" onClick={show}>{t('scep.challengeShow')}</RowAction>}
            <RowAction id="scep-ca-copy" onClick={copyIt}>{t('scep.challengeCopy')}</RowAction>
          </>,
        },
      ]} />
      {writable && (
        <div className="actions">
          <Btn icon="refresh" id="scep-ca-regenerate" write onClick={regenerateCaChallenge}>{t(challenge.configured ? 'scep.rotate' : 'scep.generateChallenge')}</Btn>
        </div>
      )}
    </>
  )
}
