/**
 * AC2: the subject labels of the issue form wear their DN tokens exactly once;
 * the email label, not a DN attribute, wears none.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen } from '@testing-library/react'
import { enT } from '../../../test/enT'

vi.mock('../../../services', () => ({
  templatesService: {
    getAll: vi.fn(() => Promise.resolve({ data: [] })),
    getForCA: vi.fn(() => Promise.resolve({ data: [] })),
  },
  ekuService: { getKnown: vi.fn().mockResolvedValue({ data: { ekus: [] } }) },
  policiesService: { getEffective: vi.fn().mockResolvedValue({ data: {} }) },
  toolsService: { decodeCsr: vi.fn() },
}))

import { IssueCertificateForm } from '../IssueCertificateForm'

const DOUBLE_TOKEN = /[（(]\s*(CN|C|ST|L|O|OU)\s*[)）]\s*[（(]\s*(CN|C|ST|L|O|OU)\s*[)）]/

describe('IssueCertificateForm DN labels', () => {
  beforeEach(() => vi.clearAllMocks())

  it('CN and the five subject fields wear their token, email wears none', () => {
    const { container } = render(
      <IssueCertificateForm cas={[{ id: 3, descr: 'Services CA', has_private_key: true }]}
        onCancel={() => {}} t={enT} onSubmit={vi.fn()} />,
    )
    for (const label of ['Common name (CN)', 'Country (C)', 'State or province (ST)', 'Locality (L)',
      'Organization (O)', 'Organizational unit (OU)']) {
      expect(screen.getByLabelText(label)).toBeInTheDocument()
    }
    expect(screen.getByLabelText('Email')).toBeInTheDocument()
    expect(container.textContent).not.toMatch(DOUBLE_TOKEN)
  })
})
