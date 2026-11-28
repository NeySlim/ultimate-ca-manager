/**
 * The loads a section of a stacked page opens with. The page gives each section a tracker;
 * a component calls `track(promise)` on its first read so the page knows when the section
 * is complete. Outside such a page the tracker passes the promise through.
 */
import { createContext, useContext } from 'react'

export const SectionLoadContext = createContext(null)

const untracked = (work) => work

export function useSectionLoad() {
  return useContext(SectionLoadContext) || untracked
}
