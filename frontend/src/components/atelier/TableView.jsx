/**
 * The mockup's tableView(): the list section of a page (`section.table-workspace`) with its toolbar,
 * the active filters, the selection bar, the table and its footer, and the caption under it
 * (what stays available, the row height and the column count). The shown columns are the user's,
 * kept in the browser when the page names a storage key; the density is one for every list (density.js).
 */
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { usePersistedState } from '../../hooks/usePersistedState'
import { useComfortable, setComfortable } from './density'
import { DataTable } from './DataTable'
import { useColumnWidths } from './columnWidths'
import { Toolbar, ToolsDivider, ColumnsButton, DensityButton } from './Toolbar'
import { ActionMenu } from './ActionMenu'
import { IconBtn } from './Btn'
import { AtelierDialog } from './AtelierDialog'

/**
 * @param {object} p  every prop of DataTable, plus:
 * @param {string} p.label  accessible name of the section
 * @param {string} [p.tableLabel]  accessible name of the table's scrolling region
 * @param {import('react').ReactNode} p.search  the toolbar's search field and selects (SearchField, FilterSelect)
 * @param {import('react').ReactNode} [p.tools]  more tools after the divider (a page's own)
 * @param {Array<{ id, icon, label, onClick }>} [p.moreTools]  icon tools, last; with the columns, the density and the export they go in one
 *   « … » beside the panel, when the toolbar is short of room
 * @param {import('react').ReactNode} [p.applied]  AppliedFilters
 * @param {import('react').ReactNode} [p.batch]  BatchBar, while rows are ticked
 * @param {string} [p.storageKey]  keeps the hidden columns and their widths (`-columns`, `-widths`); without it the
 *   list keeps its widths under a key of its own (DataTable)
 * @param {{ note: string }} [p.columnsDialog]  offers the Colonnes dialog; columns with `always` stay shown
 * @param {boolean} [p.density]  offers the density toggle, which sets every list's
 * @param {{ label: string, onClick }} [p.exporter]  the export icon of the toolbar
 */
export function TableView({
  label, tableLabel, search, tools, moreTools = [], applied, batch, storageKey, columnsDialog, density = false, exporter, busy, columns, ...table
}) {
  const { t } = useTranslation()
  const comfortable = useComfortable()
  // Kept as { hidden } so that showing every column is remembered too (an empty list would read as « no choice »)
  const [prefs, setPrefs, resetPrefs] = usePersistedState(storageKey ? `${storageKey}-columns` : null, { hidden: columns.filter((c) => c.defaultHidden).map((c) => c.id) })
  const [widths, setWidth, clearWidths] = useColumnWidths(storageKey ? `${storageKey}-widths` : null)
  const [dialog, setDialog] = useState(false)
  const hiddenSet = new Set(Array.isArray(prefs?.hidden) ? prefs.hidden : [])
  // `dropEmpty`: a column without a single value in the rows shown takes no room, unless it orders them
  const { rows = [], sort } = table
  const empty = (c) => c.dropEmpty && rows.length > 0 && sort?.key !== c.sort && !rows.some((r) => c.cell(r))
  const shown = columns.filter((c) => c.always || (!hiddenSet.has(c.id) && !empty(c)))
  const toggleColumn = (id) => setPrefs((prev) => {
    const list = Array.isArray(prev?.hidden) ? prev.hidden : []
    return { hidden: list.includes(id) ? list.filter((x) => x !== id) : [...list, id] }
  })

  const icons = [
    density && { id: 'density', icon: 'rows', label: t('table.densityComfortable'), checked: !!comfortable, onClick: () => setComfortable(!comfortable) },
    exporter && { id: 'export-list', icon: 'download', label: exporter.label, onClick: exporter.onClick },
    ...moreTools,
  ].filter(Boolean)

  return (
    <section className="table-workspace" aria-label={label} aria-busy={busy || undefined}>
      <Toolbar tools={(folded) => {
        const all = [columnsDialog && { id: 'columns', icon: 'columns', label: t('table.columns'), onClick: () => setDialog(true) }, ...icons].filter(Boolean)
        if (folded && all.length > 1) return <><ActionMenu quiet={false} label={t('table.moreTools')} items={all} />{tools}</>
        return (
          <>
            {(columnsDialog || icons.length > 0 || tools) && <ToolsDivider />}
            {columnsDialog && <ColumnsButton label={t('table.columns')} onClick={() => setDialog(true)} />}
            {icons.map((a) => (a.id === 'density'
              ? <DensityButton key={a.id} label={a.label} title={t('table.changeDensity')} pressed={a.checked} onClick={a.onClick} />
              : <IconBtn key={a.id} icon={a.icon} label={a.label} data-action={a.id} onClick={a.onClick} />))}
            {tools}
          </>
        )
      }}>
        {search}
      </Toolbar>
      {applied}
      {batch}
      {/* Réinitialiser les colonnes is in the footer, the Colonnes dialog keeps its own */}
      <DataTable label={tableLabel} columns={shown} {...(storageKey ? { columnWidths: widths, onColumnWidth: setWidth } : {})} {...table} />
      {dialog && (
        <AtelierDialog title={t('table.columnsDialogTitle')} size="narrow" onClose={() => setDialog(false)}>
          {columnsDialog.note && <p className="small muted" style={{ marginBottom: 17 }}>{columnsDialog.note}</p>}
          <div className="columns-list">
            {columns.filter((c) => !c.always).map((c) => (
              <label key={c.id} className="checkbox-line">
                {/* The dialog has room for a short header's whole label */}
                <input type="checkbox" data-column={c.id} checked={!hiddenSet.has(c.id)} onChange={() => toggleColumn(c.id)} />{c.labelFull || c.label}
                {!hiddenSet.has(c.id) && empty(c) && <span className="muted small">{t('table.columnEmpty')}</span>}
              </label>
            ))}
          </div>
          <div className="modal-actions">
            {/* Back to the page's columns: every width automatic, the columns hidden by default hidden again */}
            <button type="button" className="btn" data-action="reset-columns" onClick={() => { clearWidths(); resetPrefs() }}>{t('table.resetColumns')}</button>
            <button type="button" className="btn primary" data-write="false" data-action="close-modal" onClick={() => setDialog(false)}>{t('table.done')}</button>
          </div>
        </AtelierDialog>
      )}
    </section>
  )
}

export default TableView
