/** What the server answers when an approval policy holds what was asked, and where that request opens. */
import { useInRouterContext } from 'react-router'
import { usePermission } from '../../hooks'

/** The answer of a request held for approval, else null. */
export const heldBy = (response) => (response?.data?.approval_required ? response.data : null)

/** The page of the request *held* names, for a reader of the approvals; null otherwise. */
export function useRequestPath(held) {
  const { canAny } = usePermission()
  const inRouter = useInRouterContext()
  return held?.approval_id != null && canAny?.('read:approvals') && inRouter ? `/approvals?id=${held.approval_id}` : null
}
