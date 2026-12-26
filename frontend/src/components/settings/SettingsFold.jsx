/**
 * What a section holds but rarely changes, folded under its name, with its state beside it. The fields stay
 * mounted: one refused or found by the search (`invalid`) opens it; `lazy` mounts the content at the first opening.
 */
import { useId, useLayoutEffect, useRef, useState } from 'react'
import { Icon, Pill } from '../atelier'
import './settings.css'

export default function SettingsFold({ title, state, hint, lazy = false, grid = true, children }) {
  const id = useId()
  const root = useRef(null)
  const [open, setOpen] = useState(false)
  const [opened, setOpened] = useState(!lazy)
  // Before the paint: a link that names a field looks for it as soon as it is drawn
  useLayoutEffect(() => {
    const el = root.current
    const reveal = () => { setOpen(true); setOpened(true) }
    el.addEventListener('invalid', reveal, true)
    return () => el.removeEventListener('invalid', reveal, true)
  }, [])
  return (
    <div className="settings-fold" ref={root}>
      <h3>
        <button type="button" className="fold-toggle" aria-expanded={open} aria-controls={id} onClick={() => { setOpen(!open); setOpened(true) }}>
          <Icon name={open ? 'down' : 'right'} /><span>{title}</span>{state && <Pill tone={state[0]} label={state[1]} />}
        </button>
      </h3>
      <div className="fold-panel" id={id} role="group" aria-label={title} hidden={!open}>
        {hint && <p className="group-hint">{hint}</p>}
        {opened && (grid ? <div className="settings-grid">{children}</div> : children)}
      </div>
    </div>
  )
}
