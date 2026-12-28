import { useEntityActions } from '../../hooks/useEntityActions'

/** « Revoke it instead » left the renewal of a certificate: its revocation as from its record, for an exposed key. */
export default function RevokeExposed({ certificate }) {
  return useEntityActions({ type: 'certificate', entity: certificate, exposed: true }).modals
}
