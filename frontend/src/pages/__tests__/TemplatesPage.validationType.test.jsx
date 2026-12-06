/** Template form: the CA/Browser Forum validation type sub-block (#477). */
import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'
import './pageRenderingSetup.jsx'

vi.mock('../../services/eku.service', () => ({
  ekuService: { getKnown: vi.fn().mockResolvedValue({ data: { ekus: [] } }) },
}))

import { TemplateForm } from '../TemplatesPage'

const DV = '2.23.140.1.2.1', OV = '2.23.140.1.2.2', EV = '2.23.140.1.1'
const tpl = (policies, eku = ['serverAuth']) => ({
  id: 4, name: 'TLS', template_type: 'web_server', key_type: 'RSA-2048', digest: 'sha256', validity_days: 90,
  dn_template: {},
  extensions_template: { key_usage: ['digitalSignature'], extended_key_usage: eku, san_types: ['dns'], certificate_policies: policies },
})
const select = () => screen.getByLabelText('templates.validation.type')
const oids = () => screen.getByLabelText('templates.qc.policyOids').value

async function submitted(onSubmit) {
  fireEvent.click(screen.getByRole('button', { name: 'common.update' }))
  await waitFor(() => expect(onSubmit).toHaveBeenCalled())
  return onSubmit.mock.calls[0][0].extensions_template.certificate_policies
}

describe('TemplateForm validation type', () => {
  it('is derived from the policy OIDs, outside the eIDAS block', () => {
    render(<TemplateForm template={tpl(['1.2.3.4', OV])} onSubmit={() => {}} onCancel={() => {}} />)
    expect(select().value).toBe('ov')
    expect(screen.getByTestId('tpl-validation-type').contains(screen.queryByText('templates.qc.legalWarning'))).toBe(false)
    expect(screen.getByText('templates.validation.notice')).toBeTruthy()
    expect(screen.getByText('templates.validation.notices.ov')).toBeTruthy()
    expect(screen.getByText('templates.validation.lint')).toBeTruthy()
  })

  it('choosing a type writes exactly its OID and keeps the others', async () => {
    const onSubmit = vi.fn()
    render(<TemplateForm template={tpl(['1.2.3.4', OV])} onSubmit={onSubmit} onCancel={() => {}} />)
    fireEvent.change(select(), { target: { value: 'ev' } })
    expect(oids()).toBe(`${EV}\n1.2.3.4`)
    expect(screen.getByText('templates.validation.notices.ev')).toBeTruthy()
    expect(await submitted(onSubmit)).toEqual([EV, '1.2.3.4'])
  })

  it('None removes the reserved OIDs only', async () => {
    const onSubmit = vi.fn()
    render(<TemplateForm template={tpl([DV, '1.2.3.4'])} onSubmit={onSubmit} onCancel={() => {}} />)
    fireEvent.change(select(), { target: { value: '' } })
    expect(await submitted(onSubmit)).toEqual(['1.2.3.4'])
  })

  it('shows a conflict when two are typed by hand', () => {
    render(<TemplateForm template={tpl(['1.2.3.4'])} onSubmit={() => {}} onCancel={() => {}} />)
    expect(screen.queryByTestId('tpl-validation-conflict')).toBeNull()
    fireEvent.change(screen.getByLabelText('templates.qc.policyOids'), { target: { value: `${DV}\n${OV}` } })
    expect(select().value).toBe('conflict')
    expect(screen.getByTestId('tpl-validation-conflict')).toBeTruthy()
  })

  it('warns when the EKU has no serverAuth', () => {
    render(<TemplateForm template={tpl([DV], ['clientAuth'])} onSubmit={() => {}} onCancel={() => {}} />)
    expect(screen.getByText('templates.validation.noServerAuth')).toBeTruthy()
  })

  it('says nothing of a type when none is chosen', () => {
    render(<TemplateForm template={tpl([], ['clientAuth'])} onSubmit={() => {}} onCancel={() => {}} />)
    expect(select().value).toBe('')
    expect(screen.queryByText('templates.validation.noServerAuth')).toBeNull()
    expect(screen.queryByText(/templates\.validation\.notices\./)).toBeNull()
  })
})

describe('TemplateForm validity reminder (#477)', () => {
  it('recalls under the default validity its duration and end', () => {
    render(<TemplateForm template={tpl([])} onSubmit={() => {}} onCancel={() => {}} />)
    const input = screen.getByLabelText('templates.defaultValidity')
    const hint = within(input.closest('.field')).getByTestId('validity-hint')
    expect(hint.textContent).not.toBe('')
    expect(input.getAttribute('aria-describedby').split(' ')).toContain(hint.id)
  })
})
