/** The inspector names the CA/Browser Forum validation type the API reads from the certificate (#477). */
import { describe, it, expect, vi } from 'vitest'
import { render, screen, within } from '@testing-library/react'

vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (key) => key }) }))
vi.mock('../../../hooks', () => ({ usePermission: () => ({ hasPermission: () => false }) }))
vi.mock('../../../services/acme.service', () => ({ acmeService: { getClientOrders: vi.fn() } }))
vi.mock('../../../components/deploy/CertDeploySection', () => ({ CertDeploySection: () => <section data-testid="cert-deploy" /> }))

import { OverviewPanel } from '../inspector/OverviewPanel'

const base = {
  id: 7, common_name: 'pc.example.com', subject: 'CN=pc.example.com', serial_number: '42',
  valid_to: '2030-01-01T00:00:00Z', has_private_key: true, status: 'valid',
}
const ident = () => screen.getByText('inspector.cert.identity').closest('section')

describe('Validation type in the inspector', () => {
  it('shows the type of a certificate that carries one', () => {
    render(<OverviewPanel cert={{ ...base, validation_type: 'ov' }} title="pc" />)
    const label = within(ident()).getByText('inspector.cert.validationType')
    expect(label.nextElementSibling).toHaveTextContent('templates.validation.types.ov')
  })

  it('has no row without one', () => {
    render(<OverviewPanel cert={{ ...base, validation_type: null }} title="pc" />)
    expect(within(ident()).queryByText('inspector.cert.validationType')).toBeNull()
  })
})
