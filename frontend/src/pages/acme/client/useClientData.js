import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNotification } from '../../../contexts'
import { fetchPages } from '../../../lib/fetchAllPages'
import { acmeService } from '../../../services'

// The order list pages by 100 rows; the page shows and filters all of them
const ORDERS_MAX = 5000
const EMPTY = { orders: [], partial: null, accounts: [], providers: [], domains: [], settings: {} }
const rowsOf = (res) => res?.data || []

/**
 * What the views of the ACME client share: its orders, CA accounts, DNS providers, domains and settings.
 * `ready`: the settings were read (what the proxy assistant starts from); `errors`: why each list that was not read was not.
 */
export function useClientData() {
  const { t } = useTranslation()
  const { showError } = useNotification()
  const [data, setData] = useState(EMPTY)
  const [state, setState] = useState({ loading: true, ready: false, errors: {} })
  const seq = useRef(0)
  // A later read of the settings that fails keeps what is shown, and what is being edited
  const held = useRef(null)
  const reload = useCallback(async () => {
    const turn = ++seq.current
    setState((s) => ({ ...s, loading: true }))
    const errors = {}
    // One list that cannot be read leaves the others usable
    const read = (name, call, otherwise) => call().catch((error) => { errors[name] = error; return otherwise })
    const [orders, accounts, providers, domains, settings] = await Promise.all([
      read('orders', () => fetchPages((page) => acmeService.getClientOrders(undefined, undefined, page), { max: ORDERS_MAX }), { rows: [], complete: true }),
      read('accounts', () => acmeService.getCaAccounts()), read('providers', () => acmeService.getDnsProviders()), read('domains', () => acmeService.getDomains()),
      read('settings', () => acmeService.getClientSettings()),
    ])
    // An answer older than the last reading asked is dropped
    if (turn !== seq.current) return
    const known = settings?.data || held.current
    held.current = known
    const [failed] = Object.values(errors)
    if (known) delete errors.settings
    setData({
      orders: orders.rows, partial: orders.complete ? null : { loaded: orders.rows.length, total: orders.total },
      accounts: rowsOf(accounts), providers: rowsOf(providers), domains: rowsOf(domains), settings: known || {},
    })
    setState({ loading: false, ready: Boolean(known), errors })
    if (failed) showError(failed.message || t('messages.errors.loadFailed.acme'))
    return Boolean(settings)
  }, []) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { reload() }, [reload])
  const setOrder = useCallback((order) => setData((d) => ({ ...d, orders: d.orders.map((o) => (o.id === order.id ? order : o)) })), [])
  return { ...data, ...state, reload, setOrder }
}

/** Nothing set up yet: no order, no account, no provider, no domain, no proxy. */
export const isUnset = (d) => !d.loading && !Object.keys(d.errors).length && ![d.orders, d.accounts, d.providers, d.domains].some((l) => l.length)
  && d.settings.proxy_acme_account_id == null

const latest = (dates) => dates.filter(Boolean).reduce((a, b) => (a && Date.parse(a) >= Date.parse(b) ? a : b), null)

/** When the client last obtained, asked or missed a certificate, read from its orders. */
export function clientActivity(orders) {
  const failure = latest(orders.map((o) => o.last_error_at))
  return { failure, operation: latest([failure, ...orders.flatMap((o) => [o.created_at, o.last_renewal_at])]) }
}
