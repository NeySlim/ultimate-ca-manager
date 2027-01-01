/**
 * The accounts ACME clients opened on this server: a list with its search and states, the dock of one account
 * (its orders and challenges are read with it), and the form of an account created by hand.
 */
import { useCallback, useEffect, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { EmptyBlock, FilterChips, IconBtn, ListView, LoadCause, LoadError, NoMatch, Pill, SearchField, Toolbar, useClientList, useSortParam } from '../../../components/atelier'
import { SetupEmptyBlock } from '../../../components/shell/SetupEmptyBlock'
import { Modal } from '../../../components/atelier/Form'
import { asId, useDockSelection } from '../../../components/atelier/useDockParam'
import { useNotification } from '../../../contexts'
import { usePermission } from '../../../hooks'
import { askDeletion } from '../../../lib/confirmDeletion'
import { fetchListing } from '../../../lib/fetchAllPages'
import { stateLabel } from '../../../lib/stateLabel'
import { acmeService } from '../../../services'
import { dateOf } from '../../admin/adminDates'
import { Notice } from '../../protocols/atelierParts'
import { SlotDock } from '../../protocols/dockSlot'
import { ACCOUNT_TONES, accountContact, accountLabel } from '../../protocols/protocolStates'
import AccountDock from '../AccountDetailPanel'
import CreateAccountForm from '../CreateAccountForm'
import { useServiceActions } from '../../protocols/useServiceActions'

// Every page is read (100 a page), so the list sorts and searches them all; the newest first
const ACCOUNTS_MAX = 5000
const NEWEST = { key: 'created', asc: false }
const SORT_KEYS = ['name', 'contact', 'created', 'state', 'orders']
const SECTIONS = ['account', 'orders', 'challenges']
const STATES = ['valid', 'deactivated', 'revoked']

export default function AccountsView({ creating, onCreating, onTotal, needsCa, accountKeyTypes }) {
  const { t, i18n } = useTranslation()
  const locale = i18n?.language || 'en'
  const { showError, showConfirm } = useNotification()
  const { hasPermission } = usePermission()
  const [accounts, setAccounts] = useState([])
  const [partial, setPartial] = useState(null)
  const [loading, setLoading] = useState(true)
  const [failure, setFailure] = useState(null)
  const [query, setQuery] = useState('')
  const [state, setState] = useState('')
  const [orders, setOrders] = useState([])
  const [challenges, setChallenges] = useState([])
  const { item, selected, select, section, setSection } = useDockSelection(accounts, { ready: false, sections: SECTIONS, fallback: 'account' })

  const load = useCallback(async () => {
    setLoading(true)
    setFailure(null)
    try {
      const { rows, partial: cut } = await fetchListing((page) => acmeService.getAccounts(page), { max: ACCOUNTS_MAX })
      setAccounts(rows)
      setPartial(cut)
      onTotal?.(cut ? cut.total : rows.length)
    } catch (error) {
      setFailure(error)
      showError(error.message || t('messages.errors.loadFailed.acme'))
    } finally {
      setLoading(false)
    }
  }, []) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { load() }, [load])

  // The open account, its orders and its challenges are read once its id is in the URL (a click or a reload)
  useEffect(() => {
    if (!item || loading) return undefined
    let live = true
    const id = asId(item)
    setOrders([])
    setChallenges([])
    Promise.all([acmeService.getAccountById(id), acmeService.getOrders(id), acmeService.getChallenges(id)])
      .then(([accountRes, ordersRes, challengesRes]) => {
        if (!live) return
        select(accountRes.data || accountRes)
        setOrders(ordersRes.data || [])
        setChallenges(challengesRes.data || [])
      }, (error) => {
        if (!live) return
        showError(error.message || t('messages.errors.loadFailed.generic'))
        if (!accounts.some((a) => String(a.id) === item)) select(null)
      })
    return () => { live = false }
  }, [item, loading]) // eslint-disable-line react-hooks/exhaustive-deps

  const { run } = useServiceActions(load)
  const create = async (data) => {
    const created = await run(() => acmeService.createAccount(data), 'acme.accountCreatedSuccess', 'acme.accountCreationFailed')
    if (!created) return
    onCreating(false)
    select(created.data || created)
  }
  // The account dock has asked: no second question here
  const deactivate = async (id) => {
    if (await run(() => acmeService.deactivateAccount(id), 'acme.accountDeactivatedSuccess', 'acme.accountDeactivationFailed')) select(null)
  }
  const remove = async (id) => {
    const account = accounts.find((a) => a.id === id) || selected || { id }
    if (!await askDeletion(showConfirm, t, 'acmeAccount', accountContact(account) || accountLabel(account))) return
    if (await run(() => acmeService.deleteAccount(id), 'acme.accountDeletedSuccess', 'messages.errors.deleteFailed.generic')) select(null)
  }

  const searched = useMemo(() => {
    const q = query.trim().toLowerCase()
    return accounts.filter((a) => !q || [accountContact(a), a.account_id, a.key_type].some((v) => String(v || '').toLowerCase().includes(q)))
  }, [accounts, query])
  const list = useClientList(state ? searched.filter((a) => a.status === state) : searched, {
    resetKey: `${query}|${state}`,
    sortParam: useSortParam(NEWEST, SORT_KEYS),
    sorts: {
      name: accountLabel, contact: accountContact, created: (a) => a.created_at && Date.parse(a.created_at),
      state: (a) => (STATES.includes(a.status) ? STATES.indexOf(a.status) : null), orders: (a) => a.orders_count ?? 0,
    },
  })
  const pill = (a) => <Pill label={t(`acme.accountState.${a.status}`, { defaultValue: stateLabel(t, a.status) })} tone={ACCOUNT_TONES[a.status] || 'muted'} />
  const blank = !loading && !failure && !accounts.length

  return (
    <>
      {partial && <Notice tone="warn" role="status">{t('acme.accountsListPartial', partial)}</Notice>}
      <ListView label={t('acme.views.accounts')} caption={t('acme.accountsCaption')} icon="refresh" list={list} nameSort="name" loading={loading} blank={blank}
        toolbar={(
          <Toolbar>
            <SearchField id="acme-account-search" name="q" label={t('acme.searchAccounts')} placeholder={t('acme.searchAccounts')} value={query} onChange={setQuery} />
            <FilterChips label={t('acme.filterByState')} active={state} onChange={setState}
              views={[{ id: '', label: t('common.all'), count: accounts.length },
                ...STATES.map((s) => ({ id: s, label: t(`acme.accountStates.${s}`), count: accounts.filter((a) => a.status === s).length }))]} />
            <IconBtn icon="refresh" label={t('common.refresh')} onClick={load} />
          </Toolbar>
        )}
        title={accountLabel} status={pill} openedId={selected?.id} onOpen={select}
        error={failure && (
          <LoadError id="acme" title={t('messages.errors.loadFailed.acme')} onRetry={load} journal={hasPermission('read:audit') ? '/audit' : undefined}
            cause={<LoadCause error={{ status: failure.status, request: failure.status && 'GET /api/v2/acme/accounts', message: failure.message }} />} />
        )}
        columns={[
          { id: 'contact', label: t('acme.contact'), cell: (a) => accountContact(a) || <span className="muted">{t('acme.noContact')}</span>, kind: 'text', priority: 4,
            title: (a) => accountContact(a) || undefined, sort: 'contact' },
          { id: 'created', label: t('acme.createdOn'), labelFull: t('table.fullCreated'), cell: (a) => dateOf(a.created_at, locale) || '—', muted: true, kind: 'fit', priority: 2, labelled: true, sort: 'created' },
          { status: true, sort: 'state' },
          // A count of one or two digits: an abbreviated header where the noun is long, the noun in its title
          { id: 'orders', label: t('acme.columns.orders'), labelFull: t('acme.orders'), cell: (a) => String(a.orders_count ?? 0), kind: 'number', priority: 3, sort: 'orders' },
        ]}
        empty={blank ? (needsCa ? (
          <SetupEmptyBlock id="acme" icon="refresh" title={t('acme.emptyAccountsTitle')} text={t('acme.emptyAccountsNeedsCa')}
            action={{ label: t('protocols.status.chooseCa'), icon: 'ca', to: '/acme?tab=config', primary: true }} />
        ) : <EmptyBlock id="acme" icon="refresh" title={t('acme.emptyAccountsTitle')} text={t('acme.emptyAccountsText')} />) : (
          <NoMatch title={t('table.noResults')} text={t('table.adjustFilters')} resetLabel={t('table.clearFilters')} onReset={() => { setQuery(''); setState('') }} />
        )}
        footer={{ range: t('acme.accountsRange', list.counts(accounts.length)) }} />
      <SlotDock>{selected && (
        <AccountDock account={selected} orders={orders} challenges={challenges} section={section} onSection={setSection}
          onClose={() => select(null)} onDeactivate={deactivate} onDelete={remove} onChanged={(updated) => { select(updated); load() }} />
      )}</SlotDock>
      <Modal open={creating} onClose={() => onCreating(false)} title={t('acme.createAccountTitle')} size="sm" testId="acme-account-dialog">
        <CreateAccountForm keyTypes={accountKeyTypes} onSubmit={create} onCancel={() => onCreating(false)} />
      </Modal>
    </>
  )
}
