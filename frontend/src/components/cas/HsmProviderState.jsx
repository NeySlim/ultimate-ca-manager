/**
 * The HSM provider of a new authority: every provider is offered with its state, and one that
 * is not connected says why and can be tested on the spot (write:hsm).
 */
import { useEffect, useRef, useState } from 'react'
import { Trans, useTranslation } from 'react-i18next'
import { Link } from 'react-router'
import { Btn, Icon } from '../atelier'
import { hsmService } from '../../services'
import { usePermission } from '../../hooks'
import { isConnectionTestFailure } from '../../services/connectionTest'
import { hsmConnected } from '../../lib/hsmProviders'

/** No provider at all: where to add one. */
export function HsmNoProviders() {
  return (
    <p className="notice warn" role="note">
      <Icon name="warning" />
      <span><Trans i18nKey="cas.create.hsmNoProviderConfigured" components={{ link: <Link className="text-link" to="/hsm" /> }} /></span>
    </p>
  )
}

/** Why the chosen provider cannot be used yet, and its test; nothing when it is connected.
 * *selectId*: the provider selector, which gets the focus back when a test connects it (the button is gone).
 * *className*: a wrapper around the notice, rendered only with it. */
export function HsmProviderState({ provider, onTested, selectId, className }) {
  const tested = useRef(false)
  const connected = hsmConnected(provider)
  useEffect(() => {
    if (!connected || !tested.current) return
    tested.current = false
    const active = document.activeElement
    if (!active || active === document.body) document.getElementById(selectId)?.focus()
  }, [connected, selectId])
  if (!provider || connected) return null
  const state = <NotConnected provider={provider} onTested={async () => { tested.current = true; await onTested?.() }} />
  return className ? <div className={className}>{state}</div> : state
}

function NotConnected({ provider, onTested }) {
  const { t } = useTranslation()
  const { hasPermission } = usePermission()
  const [testing, setTesting] = useState(false)
  const [failure, setFailure] = useState('')

  const test = async () => {
    setTesting(true)
    setFailure('')
    try {
      await hsmService.testProvider(provider.id)
    } catch (error) {
      // A failed test is kept by the server as the provider's last error, read back below
      if (!isConnectionTestFailure(error)) setFailure(error?.message || '')
    }
    try { await onTested?.() } finally { setTesting(false) }
  }

  const why = provider.status === 'error'
    ? t('cas.create.hsmProviderLastTestFailed', { error: provider.error_message || '—' })
    : t('cas.create.hsmProviderUntested')
  return (
    <p className="notice warn" role="note" data-testid="hsm-provider-state">
      <Icon name="warning" />
      <span>
        {/* The state and the outcome of a test, announced when they change */}
        <span role="status">{why}{failure && <>{' '}<span>{failure}</span></>}</span>
        {hasPermission('write:hsm') ? (
          <span className="row-actions notice-actions">
            <Btn write onClick={test} disabled={testing} aria-busy={testing || undefined}>{t('common.testConnection')}</Btn>
          </span>
        ) : (
          <>{' '}<span>{t('cas.create.hsmAskAdmin')}</span></>
        )}
      </span>
    </p>
  )
}
