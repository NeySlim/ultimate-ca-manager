import { useTranslation } from 'react-i18next'
import { Pill } from '../../components/atelier'
import { crlState } from '../protocols/protocolStates'

const TONES = { current: 'good', soon: 'warn', incomplete: 'bad', expired: 'bad', none: 'muted' }

/** The state of an authority's CRL, read from its dates and from what it lists. */
export default function CrlPill({ ca }) {
  const { t } = useTranslation()
  const state = crlState(ca)
  return <Pill label={t(`crlOcsp.states.${state}`)} tone={TONES[state]} />
}
