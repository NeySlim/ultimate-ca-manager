/**
 * The state line of a protocol, the same on every protocol page: does it work, with which authority, at which
 * address, when it last served a client and last refused one. What is missing takes the place of the state
 * and leads to where it is set.
 */
import { useTranslation } from 'react-i18next'
import { CodeValue, Icon, Pill, TextLink } from '../../components/atelier'
import { compactRun } from '../../lib/relativeTime'
import { formatDate } from '../../lib/utils'

/**
 * @param {string} [stateLabel]  what the state is of, when it is not the whole service
 * @param {boolean} enabled
 * @param {string} [needsCa]  where a missing authority is chosen
 * @param {string} [turnOn]  where a disabled service is turned on
 * @param {{name: string, to?: string}} [authority]
 * @param {string} [address]  the one address clients are given; `addressLabel` when it needs its own name
 * @param {string|null} [lastOperation]  ISO date, null when there is none, undefined when the protocol does not say
 * @param {string|null} [lastFailure]
 * @param {Array<{id: string, label: string, value: import('react').ReactNode}>} [facts]  what one page adds
 */
export function ProtocolStatus({ label, stateLabel, enabled, needsCa, turnOn, authority, address, addressLabel, lastOperation, lastFailure, facts = [] }) {
  const { t } = useTranslation()
  const say = (key) => t(`protocols.status.${key}`)
  const missing = enabled && needsCa
  const link = missing ? { to: needsCa, label: say('chooseCa') } : !enabled && turnOn ? { to: turnOn, label: say('turnOn') } : null
  const state = !enabled ? { tone: 'muted', key: 'off' } : missing ? { tone: 'warn', key: 'needsCa' } : { tone: 'good', key: 'active' }
  const late = lastFailure && !(Date.parse(lastOperation) > Date.parse(lastFailure))
  const when = (date) => <time dateTime={date} title={formatDate(date, { time: true })}>{compactRun(date, t)}</time>
  return (
    <section className="protocol-status" aria-label={label}>
      <dl>
        <Cell label={stateLabel || say('state')}>
          <Pill tone={state.tone} label={say(state.key)} />
          {link && <TextLink to={link.to}>{link.label}</TextLink>}
        </Cell>
        {authority && !missing && (
          <Cell label={say('authority')}>{authority.to ? <TextLink to={authority.to}>{authority.name}</TextLink> : authority.name}</Cell>
        )}
        {address && <Cell label={addressLabel || say('address')} wide><CodeValue value={address} label={addressLabel || say('address')} /></Cell>}
        {facts.map((f) => <Cell key={f.id} label={f.label}>{f.value}</Cell>)}
        {lastOperation !== undefined && <Cell label={say('lastOperation')}>{lastOperation ? when(lastOperation) : <span className="muted">{say('none')}</span>}</Cell>}
        {lastFailure && (
          <Cell label={say('lastFailure')}><span className={late ? 'is-late' : undefined}>{late && <Icon name="warning" />}{when(lastFailure)}</span></Cell>
        )}
      </dl>
    </section>
  )
}

function Cell({ label, wide, children }) {
  return <div className={wide ? 'wide' : undefined}><dt>{label}</dt><dd>{children}</dd></div>
}

export default ProtocolStatus
