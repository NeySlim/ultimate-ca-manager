/**
 * The issue form starts from the key the server names as default for the chosen CA and
 * template, keeps a key the user picked, and never invents one when the server is silent.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, waitFor } from '@testing-library/react'

const mocks = vi.hoisted(() => ({ getEffective: vi.fn(), templates: [] }))

vi.mock('../../services', () => ({
  templatesService: {
    getAll: vi.fn(async () => ({ data: mocks.templates })),
    getForCA: vi.fn(async () => ({ data: mocks.templates })),
  },
  ekuService: { getKnown: vi.fn().mockResolvedValue({ data: { ekus: [] } }) },
  policiesService: { getEffective: mocks.getEffective },
}))

vi.mock('../../contexts', () => ({
  useNotification: () => ({ showError: vi.fn(), showSuccess: vi.fn(), showWarning: vi.fn() }),
}))

import { IssueCertificateForm } from '../certificates/IssueCertificateForm'
import { findAlgorithm } from '../../lib/keyAlgorithms'
import { LABEL, choose, field, optionValues, reviewAndIssue, type } from '../certificates/__tests__/issueFormTestUtils'

const deferred = () => { let resolve; const promise = new Promise((r) => { resolve = r }); return { promise, resolve } }

const t = (key) => key
// Family and size of the key on screen, '' when the server default is left to the server
const state = (which) => {
  const pair = findAlgorithm(field(LABEL.key).value)?.issue ?? ['', '']
  return which === 'common.keyType' ? pair[0] : pair[1]
}
const CAS = [{ id: 3, descr: 'CA three', has_private_key: true }, { id: 4, descr: 'CA four', has_private_key: true }]

function renderForm(onSubmit = vi.fn().mockResolvedValue(undefined)) {
  render(<IssueCertificateForm cas={CAS} onSubmit={onSubmit} onCancel={() => {}} t={t} />)
  return onSubmit
}
const pickTemplate = (id) => choose(LABEL.template, id)
const TEMPLATES = [
  { id: 7, name: 'EC template', key_type: 'EC-P384', dn_template: {} },
  { id: 8, name: 'Keyless template', key_type: '', dn_template: {} },
]
const pickCa = (id) => choose(LABEL.ca, id)

describe('IssueCertificateForm server default key', () => {
  beforeEach(() => { vi.clearAllMocks(); mocks.templates = [] })

  it('follows the default of the chosen CA', async () => {
    mocks.getEffective.mockImplementation(async ({ ca_id }) => ({
      data: { allowed_key_types: null, default_key_type: ca_id === '4' ? 'EC-P384' : 'RSA-3072' },
    }))
    renderForm()
    pickCa('3')
    await waitFor(() => expect(state('common.keyType')).toBe('rsa'))
    await waitFor(() => expect(state('common.keySize')).toBe('3072'))
    pickCa('4')
    await waitFor(() => expect(state('common.keyType')).toBe('ecdsa'))
    await waitFor(() => expect(state('common.keySize')).toBe('384'))
  })

  it('keeps the key the user chose when the CA changes', async () => {
    mocks.getEffective.mockImplementation(async ({ ca_id }) => ({
      data: { allowed_key_types: null, default_key_type: ca_id === '4' ? 'EC-P384' : 'RSA-3072' },
    }))
    renderForm()
    pickCa('3')
    await waitFor(() => expect(state('common.keyType')).toBe('rsa'))
    choose(LABEL.key, 'ML-DSA-65')
    pickCa('4')
    await waitFor(() => expect(mocks.getEffective).toHaveBeenCalledWith({ ca_id: '4', template_id: undefined }))
    await new Promise((r) => setTimeout(r, 20))
    expect(state('common.keyType')).toBe('ml-dsa')
  })

  it('preselects the server default when a policy restricts the key types', async () => {
    mocks.getEffective.mockImplementation(async ({ ca_id }) => ({
      data: ca_id === '4'
        ? { allowed_key_types: ['RSA-4096', 'EC-P384'], default_key_type: 'EC-P384' }
        : { allowed_key_types: null, default_key_type: 'RSA-3072' },
    }))
    renderForm()
    pickCa('3')
    await waitFor(() => expect(state('common.keySize')).toBe('3072'))
    pickCa('4')
    await waitFor(() => expect(state('common.keyType')).toBe('ecdsa'))
    await waitFor(() => expect(state('common.keySize')).toBe('384'))
  })

  it('issues RSA-4096 when a policy allows only it (#500; the allowed list alone already gives it)', async () => {
    mocks.getEffective.mockResolvedValue({ data: { allowed_key_types: ['RSA-4096'], default_key_type: 'RSA-4096' } })
    const onSubmit = renderForm()
    pickCa('3')
    await waitFor(() => expect([state('common.keyType'), state('common.keySize')]).toEqual(['rsa', '4096']))
    type(LABEL.cn, 'host.example.test')
    const sent = await reviewAndIssue(onSubmit)
    expect([sent.key_type, sent.key_size]).toEqual(['rsa', '4096'])
  })

  it('preselects a default beyond the historical four with no allowed list (date rules, #500)', async () => {
    mocks.getEffective.mockResolvedValue({ data: { allowed_key_types: null, default_key_type: 'RSA-4096' } })
    renderForm()
    pickCa('3')
    await waitFor(() => expect([state('common.keyType'), state('common.keySize')]).toEqual(['rsa', '4096']))
  })

  it('preselects nothing and submits no key when the server does not answer', async () => {
    mocks.getEffective.mockRejectedValue(new Error('down'))
    const onSubmit = renderForm()
    pickCa('3')
    await waitFor(() => expect(mocks.getEffective).toHaveBeenCalled())
    await new Promise((r) => setTimeout(r, 20))
    expect(state('common.keyType')).toBe('')
    type(LABEL.cn, 'host.example.test')
    expect((await reviewAndIssue(onSubmit)).key_type).toBeUndefined()
  })

  it('keeps the key the user chose across a keyless template and a CA change', async () => {
    mocks.templates = TEMPLATES
    mocks.getEffective.mockImplementation(async ({ ca_id }) => ({
      data: { allowed_key_types: null, default_key_type: ca_id === '4' ? 'EC-P384' : 'RSA-3072' },
    }))
    renderForm()
    pickCa('3')
    await waitFor(() => expect(state('common.keyType')).toBe('rsa'))
    choose(LABEL.key, 'ML-DSA-65')
    await waitFor(() => expect(optionValues(LABEL.template)).toContain('8'))
    pickTemplate('8')
    pickCa('4')
    await waitFor(() => expect(mocks.getEffective).toHaveBeenCalledWith({ ca_id: '4', template_id: '8' }))
    await new Promise((r) => setTimeout(r, 20))
    expect(state('common.keyType')).toBe('ml-dsa')
  })

  it('returns to the server default when a keyless template replaces a keyed one', async () => {
    mocks.templates = TEMPLATES
    mocks.getEffective.mockResolvedValue({ data: { allowed_key_types: null, default_key_type: 'RSA-3072' } })
    renderForm()
    pickCa('3')
    await waitFor(() => expect(state('common.keySize')).toBe('3072'))
    await waitFor(() => expect(optionValues(LABEL.template)).toContain('8'))
    pickTemplate('7')
    await waitFor(() => expect(state('common.keySize')).toBe('384'))
    pickTemplate('8')
    await waitFor(() => expect([state('common.keyType'), state('common.keySize')]).toEqual(['rsa', '3072']))
  })

  it('returns to the server default when the keyed template is cleared', async () => {
    mocks.templates = TEMPLATES
    mocks.getEffective.mockResolvedValue({ data: { allowed_key_types: null, default_key_type: 'RSA-3072' } })
    renderForm()
    pickCa('3')
    await waitFor(() => expect(state('common.keySize')).toBe('3072'))
    await waitFor(() => expect(optionValues(LABEL.template)).toContain('8'))
    pickTemplate('7')
    await waitFor(() => expect(state('common.keySize')).toBe('384'))
    pickTemplate('')
    await waitFor(() => expect([state('common.keyType'), state('common.keySize')]).toEqual(['rsa', '3072']))
  })

  it('keeps the key of a template over the server default of its CA and template', async () => {
    mocks.templates = TEMPLATES
    mocks.getEffective.mockResolvedValue({ data: { allowed_key_types: null, default_key_type: 'RSA-3072' } })
    renderForm()
    pickCa('3')
    await waitFor(() => expect(state('common.keySize')).toBe('3072'))
    await waitFor(() => expect(optionValues(LABEL.template)).toContain('8'))
    pickTemplate('7')
    await waitFor(() => expect(mocks.getEffective).toHaveBeenCalledWith({ ca_id: '3', template_id: '7' }))
    await new Promise((r) => setTimeout(r, 20))
    expect([state('common.keyType'), state('common.keySize')]).toEqual(['ecdsa', '384'])
  })

  it('shows no key, not the old pair default, while the new pair answer is pending or fails', async () => {
    mocks.templates = TEMPLATES
    const late = deferred()
    mocks.getEffective.mockImplementation(async ({ template_id }) => {
      if (template_id === '8') return late.promise
      return { data: { allowed_key_types: null, default_key_type: 'RSA-3072' } }
    })
    const onSubmit = renderForm()
    pickCa('3')
    await waitFor(() => expect(state('common.keySize')).toBe('3072'))
    await waitFor(() => expect(optionValues(LABEL.template)).toContain('8'))
    pickTemplate('7')
    await waitFor(() => expect(state('common.keySize')).toBe('384'))
    pickTemplate('8')
    await waitFor(() => expect(mocks.getEffective).toHaveBeenCalledWith({ ca_id: '3', template_id: '8' }))
    expect(state('common.keyType')).toBe('')
    late.resolve({ data: { allowed_key_types: null, default_key_type: 'EC-P256' } })
    await waitFor(() => expect([state('common.keyType'), state('common.keySize')]).toEqual(['ecdsa', '256']))
    // a failing answer leaves no stale key to submit
    mocks.getEffective.mockImplementation(async ({ template_id }) => {
      if (template_id === '7') return { data: { allowed_key_types: null, default_key_type: 'EC-P384' } }
      throw new Error('down')
    })
    pickTemplate('7')
    await waitFor(() => expect(state('common.keySize')).toBe('384'))
    pickTemplate('8')
    await waitFor(() => expect(state('common.keyType')).toBe(''))
    type(LABEL.cn, 'host.example.test')
    expect((await reviewAndIssue(onSubmit)).key_type).toBeUndefined()
  })

  it('keeps the key the user chose through two template changes', async () => {
    mocks.templates = TEMPLATES
    mocks.getEffective.mockResolvedValue({ data: { allowed_key_types: null, default_key_type: 'RSA-3072' } })
    renderForm()
    pickCa('3')
    await waitFor(() => expect(state('common.keyType')).toBe('rsa'))
    choose(LABEL.key, 'ML-DSA-65')
    await waitFor(() => expect(optionValues(LABEL.template)).toContain('8'))
    pickTemplate('8')
    await waitFor(() => expect(mocks.getEffective).toHaveBeenCalledWith({ ca_id: '3', template_id: '8' }))
    pickTemplate('')
    await waitFor(() => expect(mocks.getEffective).toHaveBeenCalledTimes(4))
    await new Promise((r) => setTimeout(r, 20))
    expect(state('common.keyType')).toBe('ml-dsa')
  })

  it('keeps a re-keyed key through a CA change and takes the default when the re-key names none', async () => {
    mocks.getEffective.mockImplementation(async ({ ca_id }) => ({
      data: { allowed_key_types: null, default_key_type: ca_id === '4' ? 'EC-P384' : 'RSA-3072' },
    }))
    const { unmount } = render(<IssueCertificateForm cas={CAS} initialData={{ cn: 'a.test', key_type: 'ecdsa', key_size: '521' }}
      onSubmit={vi.fn()} onCancel={() => {}} t={t} />)
    pickCa('3')
    await waitFor(() => expect(mocks.getEffective).toHaveBeenCalledWith({ ca_id: '3', template_id: undefined }))
    pickCa('4')
    await waitFor(() => expect(mocks.getEffective).toHaveBeenCalledWith({ ca_id: '4', template_id: undefined }))
    await new Promise((r) => setTimeout(r, 20))
    expect([state('common.keyType'), state('common.keySize')]).toEqual(['ecdsa', '521'])
    unmount()
    render(<IssueCertificateForm cas={CAS} initialData={{ cn: 'b.test' }} onSubmit={vi.fn()} onCancel={() => {}} t={t} />)
    pickCa('4')
    await waitFor(() => expect([state('common.keyType'), state('common.keySize')]).toEqual(['ecdsa', '384']))
  })

  it('drops the default of the previous CA when the new CA gives none', async () => {
    mocks.getEffective.mockImplementation(async ({ ca_id }) => {
      if (ca_id === '4') throw new Error('down')
      return { data: { allowed_key_types: null, default_key_type: 'RSA-3072' } }
    })
    renderForm()
    pickCa('3')
    await waitFor(() => expect(state('common.keySize')).toBe('3072'))
    pickCa('4')
    await waitFor(() => expect(state('common.keyType')).toBe(''))
  })

  it('offers every allowed key in one list and keeps the one the user picks', async () => {
    mocks.getEffective.mockResolvedValue({ data: { allowed_key_types: null, default_key_type: 'EC-P384' } })
    renderForm()
    pickCa('3')
    await waitFor(() => expect(field(LABEL.key).value).toBe('EC-P384'))
    expect(optionValues(LABEL.key)).toEqual(expect.arrayContaining(['RSA-2048', 'RSA-3072', 'EC-P256', 'EC-P384', 'ML-DSA-65']))
    choose(LABEL.key, 'RSA-3072')
    expect([state('common.keyType'), state('common.keySize')]).toEqual(['rsa', '3072'])
  })
})
