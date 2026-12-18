/**
 * Smart Import result: a cross-certificate attached to a held root is a success, one left out is reported (#400).
 */
import { describe, it, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key, vars) => (vars?.count !== undefined ? `${key}:${vars.count}` : key) }),
}))

import { ImportResultStep } from '../SmartImport'

const show = (result) => render(<ImportResultStep importResult={result} onReset={() => {}} onDone={() => {}} />)

describe('ImportResultStep cross-certificates', () => {
  it('reports an attached cross-certificate as imported', () => {
    show({ cas_imported: 0, warning_details: [{ code: 'cross_certificate_attached' }], warnings: [], errors: [] })
    expect(screen.getByText('import.importComplete')).toBeInTheDocument()
    expect(screen.getByTestId('cross-attached').textContent).toContain('import.crossAttached:1')
    expect(screen.queryByText('import.noObjectsImported')).toBeNull()
  })

  it('reports a skipped cross-certificate without calling it imported', () => {
    show({ cas_imported: 0, warning_details: [{ code: 'cross_certificate_skipped' }, { code: 'cross_certificate_skipped' }], warnings: [], errors: [] })
    expect(screen.getByText('import.noObjectsImported')).toBeInTheDocument()
    expect(screen.getByTestId('cross-skipped').textContent).toContain('import.crossSkipped:2')
    expect(screen.queryByTestId('cross-attached')).toBeNull()
  })

  it('shows neither line for an ordinary import', () => {
    show({ cas_imported: 1, warning_details: [], warnings: [], errors: [] })
    expect(screen.queryByTestId('cross-attached')).toBeNull()
    expect(screen.queryByTestId('cross-skipped')).toBeNull()
  })
})

describe('ImportResultStep parents to confirm', () => {
  it('lists each CA left without a parent whose signature cannot be verified', () => {
    show({ cas_imported: 2, warning_details: [], warnings: [], errors: [],
           unverifiable_parents: [{ ca_id: 4, ca_name: 'Child', candidate: { id: 3, name: 'Root' }, algorithm: 'GOST2012-256' }] })
    expect(screen.getByTestId('unverifiable-parents').textContent).toContain('import.unverifiableParent')
    expect(screen.getByTestId('unverifiable-parents').textContent).not.toContain('Unnamed')
  })

  it('does not ask to confirm a parent the server did not name (read:cas scope)', () => {
    show({ cas_imported: 1, warning_details: [], warnings: [], errors: [],
           unverifiable_parents: [{ ca_id: 4, ca_name: 'Child', candidate: null, algorithm: 'GOST2012-256' }] })
    expect(screen.getByTestId('unverifiable-parents').textContent).toContain('import.unverifiableParentUnnamed')
  })

  it('shows no such block otherwise', () => {
    show({ cas_imported: 1, warning_details: [], warnings: [], errors: [] })
    expect(screen.queryByTestId('unverifiable-parents')).toBeNull()
  })
})

describe('ImportResultStep pending CAs (#504)', () => {
  it('reports a CA completed in place of a new one as imported', () => {
    show({ cas_imported: 0, cas_completed: 1, warning_details: [], warnings: [], errors: [] })
    expect(screen.getByText('import.importComplete')).toBeInTheDocument()
    expect(screen.getByTestId('cas-completed').textContent).toContain('import.casCompleted:1')
  })

  it('names the keyless duplicate in the page language, other warnings as sent', () => {
    const message = 'CA "Copy" (ID 9) holds the same certificate without its key'
    show({ cas_completed: 1, errors: [], warnings: [message, 'other warning'],
           warning_details: [{ code: 'keyless_duplicate_ca', duplicate_id: 9, duplicate_name: 'Copy', message }] })
    expect(screen.getByText('cas.keylessDuplicate')).toBeInTheDocument()
    expect(screen.queryByText(message)).toBeNull()
    expect(screen.getByText('other warning')).toBeInTheDocument()
  })
})
