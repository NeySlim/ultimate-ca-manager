import { useNotification } from '../contexts/NotificationContext'

// Outside a NotificationProvider (a test, a page drawn alone) there is no toast: the caller shows the copy itself
export function useNotificationIfAny() {
  try {
    return useNotification()
  } catch {
    return null
  }
}

export default useNotificationIfAny
