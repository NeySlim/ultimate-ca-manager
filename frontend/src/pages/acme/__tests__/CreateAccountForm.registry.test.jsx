/** The keys of an account created on the server: those the server says it makes (`account_key_types`), no list of the form's own. */
import { describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key, o) => (o?.name ? `${key}:${o.name}` : key) }),
}))
vi.mock('../../../contexts', () => ({ useNotification: () => ({ showWarning: vi.fn() }) }))

import CreateAccountForm from '../CreateAccountForm'

const CLASSICAL = ['RSA-2048', 'RSA-4096', 'EC-P256', 'EC-P384']
const MLDSA = ['ML-DSA-44', 'ML-DSA-65', 'ML-DSA-87']

function renderForm(keyTypes) {
  const onSubmit = vi.fn()
  const form = (types) => <CreateAccountForm keyTypes={types} onSubmit={onSubmit} onCancel={vi.fn()} />
  const { rerender } = render(form(keyTypes))
  fireEvent.change(screen.getByLabelText('common.emailAddress'), { target: { value: 'a@example.com' } })
  fireEvent.click(screen.getByRole('checkbox'))
  return { onSubmit, offer: (types) => rerender(form(types)) }
}
const list = () => screen.getByLabelText('common.keyType')
const values = () => [...list().options].map((o) => o.value)
const pick = (value) => fireEvent.change(list(), { target: { value } })
const submit = () => fireEvent.submit(list().closest('form'))

describe('CreateAccountForm key types', () => {
  it.each([['everything', [...CLASSICAL, ...MLDSA]], ['what a FIPS module approves', [...CLASSICAL, 'ML-DSA-65']], ['no ML-DSA', CLASSICAL]])(
    'offers what the server makes: %s', (_case, types) => {
      renderForm(types)
      expect(values()).toEqual(types)
    })

  it('names them, ML-DSA as post-quantum, and says nothing of Let\'s Encrypt', () => {
    renderForm([...CLASSICAL, ...MLDSA])
    expect([...list().options].map((o) => o.textContent)).toEqual(
      ['RSA 2048', 'RSA 4096', 'ECDSA P-256', 'ECDSA P-384', ...MLDSA.map((n) => `acme.accountKeyPostQuantum:${n}`)])
    pick('ML-DSA-65')
    expect(screen.queryByText('acme.accountKeyMldsaSupport')).toBeNull()
  })

  it('starts on RSA 2048', () => {
    const { onSubmit } = renderForm([...CLASSICAL, ...MLDSA])
    submit()
    expect(onSubmit).toHaveBeenCalledWith(expect.objectContaining({ key_type: 'RSA-2048' }))
  })

  it.each([...CLASSICAL, ...MLDSA])('sends %s as picked', (label) => {
    const { onSubmit } = renderForm([...CLASSICAL, ...MLDSA])
    pick(label)
    submit()
    expect(onSubmit).toHaveBeenCalledWith(expect.objectContaining({ key_type: label }))
  })

  it('sends the key it shows when the one picked is withdrawn', () => {
    const { onSubmit, offer } = renderForm([...CLASSICAL, ...MLDSA])
    pick('ML-DSA-44')
    offer(CLASSICAL)
    expect(list()).toHaveValue('RSA-2048')
    submit()
    expect(onSubmit).toHaveBeenCalledWith(expect.objectContaining({ key_type: 'RSA-2048' }))
  })

  it('leaves the key to the server while the server has not said which it makes', () => {
    const { onSubmit } = renderForm(undefined)
    expect(list()).toBeDisabled()
    submit()
    expect(onSubmit.mock.calls[0][0].key_type).toBeUndefined()
  })
})
