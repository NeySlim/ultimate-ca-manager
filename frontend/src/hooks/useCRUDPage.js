import { useState, useEffect, useCallback } from 'react'
import { useNotification } from '../contexts'
import { remembered } from '../lib/sharedRequest'

/**
 * useCRUDPage - shared state and handlers for CRUD management pages.
 *
 * @param {Object} options
 * @param {Function} options.loadFn       - async fn that returns the items array (already unwrapped: res.data)
 * @param {string}   [options.loadErrorMsg] - fallback i18n message key or string shown on load failure
 * @returns {Object} CRUD state + handlers
 */
// `peekFn`: the rows the tab last read, shown while `loadFn` reads them again
export function useCRUDPage({ loadFn, peekFn = null, loadErrorMsg = 'Failed to load data' }) {
  const { showError } = useNotification()

  const [items, setItems] = useState([])
  const [loading, setLoading] = useState(true)
  const [selectedItem, setSelectedItem] = useState(null)
  const [showModal, setShowModal] = useState(false)
  const [editing, setEditing] = useState(null)
  const [saving, setSaving] = useState(false)
  const [deleteTarget, setDeleteTarget] = useState(null)

  const loadData = useCallback(async () => {
    const memory = remembered(peekFn)
    const kept = Array.isArray(memory)
    try {
      if (kept) { setItems(memory); setLoading(false) } else setLoading(true)
      const result = await loadFn()
      setItems(Array.isArray(result) ? result : [])
    } catch (err) {
      // Rows shown from memory are not the server's: they go with the failed read
      if (kept) setItems([])
      showError(err.message || loadErrorMsg)
    } finally {
      setLoading(false)
    }
  }, [loadFn, peekFn, showError, loadErrorMsg])

  useEffect(() => { loadData() }, [loadData])

  const openCreateModal = useCallback(() => { setEditing(null); setShowModal(true) }, [])
  const openEditModal = useCallback((item) => { setEditing(item); setShowModal(true) }, [])
  const closeModal = useCallback(() => { setShowModal(false); setEditing(null) }, [])

  return {
    items, setItems,
    loading,
    selectedItem, setSelectedItem,
    showModal, setShowModal,
    editing, setEditing,
    saving, setSaving,
    deleteTarget, setDeleteTarget,
    loadData,
    openCreateModal,
    openEditModal,
    closeModal,
  }
}
