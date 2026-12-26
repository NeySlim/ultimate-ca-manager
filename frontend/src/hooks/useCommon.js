/** Shared state hooks of the pages. */
import { useState, useCallback } from 'react'

/**
 * Hook for managing multiple modals
 */
export function useModals(modalNames = []) {
  const initialState = modalNames.reduce((acc, name) => ({ ...acc, [name]: false }), {})
  const [modals, setModals] = useState(initialState)

  const open = useCallback((name) => {
    setModals(prev => ({ ...prev, [name]: true }))
  }, [])

  const close = useCallback((name) => {
    setModals(prev => ({ ...prev, [name]: false }))
  }, [])

  const toggle = useCallback((name) => {
    setModals(prev => ({ ...prev, [name]: !prev[name] }))
  }, [])

  const closeAll = useCallback(() => {
    setModals(initialState)
  }, [initialState])

  return { modals, open, close, toggle, closeAll }
}
