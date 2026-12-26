/**
 * What a view puts in the head of its page. Where a form's save bar stands: in the page head, which does not scroll and covers no field; on a phone, or on
 * a page without a head, at the foot of the form. children(inHead): the bar.
 */
import { useLayoutEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import { usePhoneWidth } from '../../hooks/useMediaQuery'
import { useSaveBarFocus } from '../../hooks/useSaveBarFocus'

export const HEAD_BAR = 'page-head-bar'
export const HEAD_ACTIONS = 'page-head-actions'

export function HeadBar({ children }) {
  const phone = usePhoneWidth()
  const [head, setHead] = useState(null)
  useLayoutEffect(() => { setHead(phone ? null : document.getElementById(HEAD_BAR)) }, [phone])
  useSaveBarFocus(!head)
  return head ? createPortal(children(true), head) : children(false)
}

/** The page actions of a view drawn further down (a tab of the page): in the head (PageHead `slot`), in place without one. */
export function HeadActions({ children }) {
  const [head, setHead] = useState(null)
  useLayoutEffect(() => { setHead(document.getElementById(HEAD_ACTIONS)) }, [])
  return head ? createPortal(children, head) : children
}

/** A bar that goes with the last change hands the focus it held to the page's title, never to nothing. */
export function useFocusKept(ref, to = () => document.getElementById('main-title')) {
  useLayoutEffect(() => {
    const bar = ref.current
    return () => { if (bar?.contains(document.activeElement)) to()?.focus({ preventScroll: true }) }
  }, []) // eslint-disable-line react-hooks/exhaustive-deps
}

export default HeadBar
