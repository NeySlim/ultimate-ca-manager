/**
 * Templates: the mockup's templates module, a simplePage() list (here Source, Validité, Clé par
 * défaut, Utilisations, État) with its one-object dock. What the product has more (search, the
 * source filter, sort, create, import, edit, duplicate, activate, export, delete, the preview and
 * the subject, extensions and enrollment of a template) takes the page head, the toolbar, the dock
 * actions with their « ⋯ » menu, and further dock tabs.
 */
import { useState, useEffect, useMemo, useCallback, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { TemplatePreviewModal } from '../components'
import { Modal, Input, Select, Textarea, ToggleSwitch } from '../components/atelier/Form'
import {
  Zone, Icon, Btn, IconBtn, Pill, PageHead, Toolbar, SearchField, FilterChips, FilterSelect, ListView, Dock, DockBody, Section, Facts,
  LoadError, LoadCause, EmptyBlock, NoMatch, useClientList, useSortParam,
} from '../components/atelier'
import { useDockSelection } from '../components/atelier/useDockParam'
import { fact } from '../components/atelier/facts'
import { Breakable } from '../components/atelier/Breakable'
import { DurationField } from '../components/atelier/DurationField'
import { WithTip } from '../components/atelier/HelpTip'
import { sectionHint } from '../components/atelier/sectionHint'
import { hintAsTip } from '../components/atelier/hintRule'
import { daysDuration, durationBody, durationErrorText, durationFromStored, durationProblem, subDayWords } from '../lib/duration'
import { templatesService } from '../services'
import { useNotification } from '../contexts'
import { usePermission, usePersistedState, useCRUDPage } from '../hooks'
import { downloadBlob } from '../lib/utils'
import { dnLabel } from '../lib/dnLabel'
import { VALIDITY } from '../constants/config'
import { KEY_ALGORITHMS, isUsable, groupedOptions } from '../lib/keyAlgorithms'
import { keyLabel } from '../lib/certificateDetail'
import { signatureHashName } from '../lib/signatureName'
import { useKeyPlatform } from '../lib/policyAlgorithms'
import { BrainpoolNotice } from '../components/BrainpoolNotice'
import { ekuService } from '../services/eku.service'
import {
  buildExtensionsTemplate, qcFormFromStored, emptyQcForm, parsePolicyOids,
  QC_TYPES, QC_SEMANTICS, ETSI_POLICY_PRESETS, VALIDATION_TYPES, validationTypeOf, withValidationType, templateValidationType
} from '../lib/templateExtensions'
import { customExtensionsPayload, rowsFromStored, truncateHex } from '../lib/customExtensions'
import { CustomExtensionsEditor } from '../components/CustomExtensionsEditor'
import { CN_PATTERN_VARIABLES, cnPatternNonUnique, cnPatternSource } from '../lib/cnPattern'
import { CertMenu } from './certificates/inspector/CertMenu'
import { PhoneMoreActions } from './pki/PhoneMoreActions'
import { templateText } from './pki/systemTexts'

const TEMPLATE_SECTIONS = ['overview', 'subject', 'extensions', 'enrollment']
const BY_NAME = { key: 'name', asc: true }
const TEMPLATE_SORT_KEYS = ['name', 'source', 'validity_days', 'key', 'usage_count', 'state']

export default function TemplatesPage() {
  const { t } = useTranslation()
  const { showSuccess, showError, showWarning, showConfirm } = useNotification()
  const { canWrite, canDelete, hasPermission } = usePermission()
  const fileRef = useRef(null)
  
  // Hook: CRUD state
  const loadFn = useCallback(async () => {
    setLoadError(null)
    try {
      const res = await templatesService.getAll()
      return res.data || []
    } catch (error) {
      setLoadError(error)
      throw error
    }
  }, [])
  const {
    items: templates,
    loading,
    showModal: showTemplateModal, setShowModal: setShowTemplateModal,
    editing: editingTemplate, setEditing: setEditingTemplate,
    loadData,
  } = useCRUDPage({ loadFn, loadErrorMsg: t('messages.errors.loadFailed.templates') })

  // Modals (page-specific)
  const [showImportModal, setShowImportModal] = useState(false)
  const [showPreviewModal, setShowPreviewModal] = useState(false)

  // List: the search, the source and state filters (kept), the open tab and the menu
  const [query, setQuery] = useState('')
  const [source, setSource] = usePersistedState('ucm-templates-source', '')
  const [state, setState] = usePersistedState('ucm-templates-state', '')
  const [menuOpen, setMenuOpen] = useState(false)
  const [loadError, setLoadError] = useState(null)
  // The open template and its section live in the URL; the palette's former ?selected= still opens it
  const { selected: selectedTemplate, select: setSelectedTemplate, section, setSection } = useDockSelection(templates, {
    ready: !loading && !loadError, sections: TEMPLATE_SECTIONS, aliases: ['selected'],
  })

  // Import state
  const [importFile, setImportFile] = useState(null)
  const [importJson, setImportJson] = useState('')
  const [importing, setImporting] = useState(false)

  // ============= ACTIONS =============
  
  const handleCreateTemplate = async (data) => {
    try {
      const created = await templatesService.create(data)
      showSuccess(t('messages.success.create.template'))
      setShowTemplateModal(false)
      setEditingTemplate(null)
      loadData()
      setSelectedTemplate(created)
    } catch (error) {
      showError(error.message || t('messages.errors.createFailed.template'))
    }
  }

  const handleUpdateTemplate = async (data) => {
    try {
      await templatesService.update(editingTemplate.id, data)
      showSuccess(t('messages.success.update.template'))
      setShowTemplateModal(false)
      setEditingTemplate(null)
      loadData()
      if (selectedTemplate?.id === editingTemplate.id) {
        setSelectedTemplate({ ...selectedTemplate, ...data })
      }
    } catch (error) {
      showError(error.message || t('messages.errors.updateFailed.template'))
    }
  }

  const handleDeleteTemplate = async (template) => {
    const confirmed = await showConfirm(t('messages.confirm.delete.template'), {
      title: t('templates.deleteTemplate'),
      confirmText: t('common.delete'),
      variant: 'danger'
    })
    if (!confirmed) return
    try {
      await templatesService.delete(template.id)
      showSuccess(t('messages.success.delete.template'))
      if (selectedTemplate?.id === template.id) setSelectedTemplate(null)
      loadData()
    } catch (error) {
      showError(error.message || t('messages.errors.deleteFailed.template'))
    }
  }

  const handleDuplicateTemplate = async (template) => {
    try {
      const duplicated = await templatesService.duplicate(template.id)
      showSuccess(t('messages.success.duplicate.template'))
      loadData()
      setSelectedTemplate(duplicated)
    } catch (error) {
      showError(error.message || t('messages.errors.duplicateFailed.template'))
    }
  }

  const handleToggleActive = async (template) => {
    const active = template.is_active === false
    try {
      const res = await templatesService.update(template.id, { is_active: active })
      const updated = res?.data || res
      showSuccess(t(active ? 'templates.activated' : 'templates.deactivated'))
      loadData()
      if (updated?.id) setSelectedTemplate({ ...template, ...updated })
    } catch (error) {
      showError(error.message || t('messages.errors.updateFailed.template'))
    }
  }

  const handleExportTemplate = async (template) => {
    try {
      const data = await templatesService.export(template.id)
      const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' })
      downloadBlob(blob, `${template.name || 'template'}.json`)
      showSuccess(t('messages.success.export.template'))
    } catch (error) {
      showError(error.message || t('messages.errors.exportFailed.template'))
    }
  }

  const handleImportTemplate = async () => {
    if (!importFile && !importJson.trim()) return
    setImporting(true)
    try {
      // The import endpoint reads the export format, one template or an array
      const formData = new FormData()
      if (importFile) {
        formData.append('file', importFile)
      } else {
        formData.append('json_content', importJson)
      }
      const res = await templatesService.import(formData)
      const { imported = 0, updated = 0, skipped = 0, skipped_items: items = [] } = res?.data || {}
      if (skipped > 0 || imported + updated === 0) {
        const summary = t('templates.importSummary', { imported, updated, skipped })
        // One skipped template per line, under the translated counts
        showWarning([summary, ...items].join('\n'))
      } else {
        showSuccess(t('messages.success.import.template'))
      }
      if (imported + updated > 0) {
        setShowImportModal(false)
        setImportFile(null)
        setImportJson('')
        loadData()
      }
    } catch (error) {
      showError(error.message || t('messages.errors.importFailed.template'))
    } finally {
      setImporting(false)
    }
  }

  const dialogs = (
    <>
      {/* Template: create or edit */}
      <Modal open={showTemplateModal} onClose={() => { setShowTemplateModal(false); setEditingTemplate(null) }}
        title={editingTemplate ? t('templates.editTemplate') : t('templates.createTemplate')} size="xl" testId="template-form-dialog">
        <TemplateForm
          template={editingTemplate}
          onSubmit={editingTemplate ? handleUpdateTemplate : handleCreateTemplate}
          onCancel={() => { setShowTemplateModal(false); setEditingTemplate(null) }}
        />
      </Modal>

      {/* Import: a JSON file, or the JSON pasted */}
      <Modal open={showImportModal} onClose={() => { if (!importing) setShowImportModal(false) }} title={t('templates.importTemplate')}
        subtitle={t('templates.importDescription')} size="sm" testId="template-import-dialog">
        <form noValidate onSubmit={(e) => { e.preventDefault(); handleImportTemplate() }}>
          <div className="form-fields">
            <div className="field full">
              <label htmlFor="tpl-import-file">{t('templates.templateFile')}</label>
              <input id="tpl-import-file" ref={fileRef} type="file" accept=".json" onChange={(e) => { setImportFile(e.target.files[0]); setImportJson('') }} />
            </div>
            <Textarea id="tpl-import-json" label={t('templates.pasteJsonContent')} mono rows={6} spellCheck={false} value={importJson}
              hint={t('templates.orPasteJson')}
              onChange={(e) => { setImportJson(e.target.value); setImportFile(null); if (fileRef.current) fileRef.current.value = '' }}
              placeholder='{"name": "My Template", "validity_days": 365, ...}' />
          </div>
          <div className="modal-actions">
            <button type="button" className="btn" data-action="close-modal" onClick={() => setShowImportModal(false)} disabled={importing || undefined}>{t('common.cancel')}</button>
            <button type="submit" className="btn primary" disabled={importing || (!importFile && !importJson.trim()) || undefined}>
              <Icon name="upload" />{importing ? t('common.loading') : t('templates.importTemplate')}
            </button>
          </div>
        </form>
      </Modal>

      {/* Template Preview Modal */}
      <TemplatePreviewModal
        open={showPreviewModal}
        onClose={() => setShowPreviewModal(false)}
        template={selectedTemplate}
      />
    </>
  )

  // ============= LIST =============

  const tplState = (tpl) => (tpl.is_active === false ? 'inactive' : 'active')
  const tplPill = (tpl) => (tplState(tpl) === 'active'
    ? <Pill label={t('templates.module.states.active')} tone="good" />
    : <Pill label={t('templates.module.states.inactive')} tone="muted" />)
  const tplSource = (tpl) => (tpl.is_system ? t('templates.system') : t('templates.custom'))
  const tplName = (tpl) => templateText(t, tpl, 'name')
  // A template shorter than a day, or between whole days, reads in hours and minutes (#477)
  const tplValidity = (tpl) => (tpl.no_expiry ? t('common.noExpiry')
    : subDayWords(tpl.validity_seconds, t) || t('templates.module.validity', { count: tpl.validity_days || VALIDITY.TEMPLATE_DEFAULT_DAYS }))
  const tplKey = (tpl) => keyLabel(tpl.key_type) || '—'
  const tplUses = (tpl) => t('templates.module.usesCount', { count: tpl.usage_count || 0 })
  const searched = useMemo(() => {
    const q = query.trim().toLowerCase()
    return templates.filter((tpl) => (!source || (source === 'system') === !!tpl.is_system)
      && (!q || [tpl.name, tpl.description, tplName(tpl), tplSource(tpl)].some((v) => String(v || '').toLowerCase().includes(q))))
  }, [templates, source, query]) // eslint-disable-line react-hooks/exhaustive-deps
  const present = ['active', 'inactive'].filter((s) => templates.some((tpl) => tplState(tpl) === s))
  const active = present.includes(state) ? state : ''
  const rows = useMemo(() => searched.filter((tpl) => !active || tplState(tpl) === active), [searched, active])
  // The API sends every template: sorted and paged here, the sort in the address
  const sortParam = useSortParam(BY_NAME, TEMPLATE_SORT_KEYS)
  const tplList = useClientList(rows, {
    sortParam,
    resetKey: `${query}|${source}|${active}`,
    sorts: {
      name: tplName, source: tplSource, validity_days: (x) => x.validity_seconds || (x.validity_days || VALIDITY.TEMPLATE_DEFAULT_DAYS) * 86400,
      key: (x) => keyLabel(x.key_type), usage_count: (x) => x.usage_count || 0, state: (x) => (tplState(x) === 'active' ? 0 : 1),
    },
  })
  const views = [
    { id: '', label: t('common.all'), count: templates.length },
    ...present.map((s) => ({ id: s, label: t(`templates.module.states.${s}`), count: templates.filter((tpl) => tplState(tpl) === s).length })),
  ]
  const narrowed = Boolean(query.trim() || source || active)
  const write = canWrite('templates')
  const create = write ? { label: t('templates.createTemplate'), icon: 'plus', onClick: () => { setEditingTemplate(null); setShowTemplateModal(true) }, write: true, primary: true } : undefined

  // An open system template leaves the dock when the system templates are filtered out
  useEffect(() => {
    if (selectedTemplate && source === 'custom' && selectedTemplate.is_system) setSelectedTemplate(null)
  }, [source, selectedTemplate, setSelectedTemplate])

  // ============= DOCK =============

  const open = selectedTemplate ? (templates.find((x) => x.id === selectedTemplate.id) ? { ...templates.find((x) => x.id === selectedTemplate.id), ...selectedTemplate } : selectedTemplate) : null
  const openTemplate = (tpl) => {
    setSelectedTemplate(tpl)
  }
  const ext = open?.extensions_template || {}
  const pinned = Object.entries(open?.pinned_subject_fields || {})
  // A rule switched on or off is a state; a value not set is an absence, in grey
  const onOff = (label, v) => ({ label, state: v ? ['good', t('common.enabled')] : ['muted', t('common.disabled')] })
  const markers = open ? [
    open.ad_derived_subject && t('templates.adDerivedBadge'),
    open.autoenroll_enabled && t('templates.autoenrollBadge'),
    open.allowed_ad_group && t('templates.enrollAclBadge'),
    pinned.length > 0 && t('templates.pinnedSubjectBadge'),
  ].filter(Boolean) : []
  const menuItems = open ? [
    { id: 'preview', icon: 'eye', label: t('templates.module.preview'), onClick: () => setShowPreviewModal(true) },
    write && { id: 'duplicate', icon: 'copy', label: t('common.copy'), write: true, onClick: () => handleDuplicateTemplate(open) },
    write && { id: 'toggle', icon: open.is_active === false ? 'check' : 'block', label: open.is_active === false ? t('templates.activate') : t('common.deactivate'), write: true, onClick: () => handleToggleActive(open) },
    canDelete('templates') && !open.is_system && { id: 'delete', icon: 'close', label: t('common.delete'), danger: true, write: true, onClick: () => handleDeleteTemplate(open) },
  ].filter(Boolean) : []
  const list = (items, empty) => (items?.length
    ? <ul className="record-list">{items.map((x) => <li key={x}><div className="rl-main"><span className="mono">{x}</span></div></li>)}</ul>
    : <p className="muted small">{empty}</p>)

  const dock = open && (
    <Dock label={t('atelier.detailOf', { name: t('common.templates') })} tabsLabel={t('atelier.openItem')} activeKey={open.id}
      tabs={[{ key: open.id, title: tplName(open), icon: 'template' }]} onClose={() => setSelectedTemplate(null)}>
      <DockBody icon="template" title={tplName(open)} badge={tplPill(open)} section={section} onSection={setSection}
        sectionsLabel={t('atelier.sectionsOf', { name: tplName(open) })}
        sections={[['overview', t('atelier.overview')], ['subject', t('templates.module.sections.subject')], ['extensions', t('templates.module.sections.extensions')], ['enrollment', t('templates.enrollment')]]}
        actions={<>
          <Btn icon="download" id="template-export" onClick={() => handleExportTemplate(open)}>{t('common.export')}</Btn>
          {write && (
            <Btn icon="settings" id="template-edit" write disabled={open.is_system || undefined}
              title={open.is_system ? t('templates.systemNotEditable') : undefined}
              onClick={() => { setEditingTemplate(open); setShowTemplateModal(true) }}>{t('common.edit')}</Btn>
          )}
          <IconBtn quiet icon="more" title={false} label={t('templates.module.moreActions', { name: tplName(open) })} data-template-menu={open.id} onClick={() => setMenuOpen(true)} />
        </>}>
        {section === 'overview' && (
          <div className="module-detail">
            <Section title={t('atelier.properties')}>
              <Facts items={[
                [t('templates.source'), tplSource(open)],
                [t('common.validity'), tplValidity(open)],
                fact(t('templates.module.defaultKey'), keyLabel(open.key_type)),
                fact(t('common.digest'), open.digest && signatureHashName(open.digest)),
                [t('templates.module.uses'), tplUses(open)],
                { label: t('atelier.state'), state: tplState(open) === 'active' ? ['good', t('templates.module.states.active')] : ['muted', t('templates.module.states.inactive')] },
                markers.length > 0 && [t('templates.module.markers'), markers.join(', ')],
              ]} />
            </Section>
            <Section title={t('atelier.summary')}><p className="summary">{templateText(t, open, 'description') || t('templates.module.noDescription')}</p></Section>
          </div>
        )}
        {section === 'subject' && (
          <div className="module-detail">
            <Section title={t('templates.subjectTemplate')}>
              <Facts items={[
                fact(dnLabel(t, 'commonName'), open.dn_template?.CN),
                fact(dnLabel(t, 'organization'), open.dn_template?.O),
                fact(dnLabel(t, 'orgUnit'), open.dn_template?.OU),
                fact(dnLabel(t, 'country'), open.dn_template?.C),
                fact(dnLabel(t, 'state'), open.dn_template?.ST),
                fact(dnLabel(t, 'locality'), open.dn_template?.L),
                fact(t('common.email'), open.dn_template?.emailAddress && <Breakable text={open.dn_template.emailAddress} />),
              ]} />
            </Section>
            <Section title={t('templates.module.sections.rules')}>
              <Facts items={[
                onOff(t('templates.adDerivedSubject'), open.ad_derived_subject),
                fact(t('templates.cnPattern'), open.subject_cn_pattern && <span className="mono">{open.subject_cn_pattern}</span>,
                  { long: true, sub: open.subject_cn_keep_path ? t('templates.cnPatternKeepPath') : undefined }),
                onOff(t('templates.enforceSanTypes'), open.enforce_san_types),
                fact(t('templates.module.sanTypes'), (ext.san_types || []).join(', ')),
              ]} />
            </Section>
          </div>
        )}
        {section === 'extensions' && (
          <div className="module-detail">
            <Section title={t('details.ext.keyUsage')}>{list(ext.key_usage, t('templates.module.none'))}</Section>
            <Section title={t('details.ext.extKeyUsage')}>{list(ext.extended_key_usage, t('templates.module.none'))}</Section>
            {templateValidationType(open) && (
              <Section title={t('templates.validation.title')}>
                {/* The value alone under its title, in the record list of the sections beside it */}
                <ul className="record-list"><li><div className="rl-main"><span>{templateValidationType(open) === 'conflict'
                  ? t('templates.validation.conflictOption') : t(`templates.validation.types.${templateValidationType(open)}`)}</span></div></li></ul>
              </Section>
            )}
            {(ext.qc_statements || ext.certificate_policies?.length > 0) && (
              <Section title={t('templates.qc.title')}>{list([...Object.keys(ext.qc_statements || {}), ...(ext.certificate_policies || [])], t('templates.module.none'))}</Section>
            )}
            {(open.custom_extensions?.length > 0 || open.custom_extensions_error) && (
              <Section title={t('customExtensions.title')}>
                <StoredExtensionsError error={open.custom_extensions_error} />
                <ul className="record-list">
                  {(open.custom_extensions || []).map((e) => (
                    <li key={e.oid}>
                      <div className="rl-main"><strong className="mono">{e.oid}</strong><span className="rl-meta mono" title={e.value}>{truncateHex(e.value)}</span></div>
                      {e.critical && <Pill label={t('customExtensions.critical')} tone="warn" icon="warning" />}
                    </li>
                  ))}
                </ul>
              </Section>
            )}
          </div>
        )}
        {section === 'enrollment' && (
          <div className="module-detail">
            <Section title={t('templates.enrollment')}>
              <Facts items={[
                onOff(t('templates.autoenrollEnabled'), open.autoenroll_enabled),
                fact(t('templates.allowedAdGroup'), open.allowed_ad_group, { long: true, absent: t('templates.allowedAdGroupUnset') }),
                fact(t('templates.pinnedSubjectFields'), pinned.map(([k, v]) => `${k}=${v}`).join(', '), { long: true, absent: t('templates.pinnedSubjectFieldsUnset') }),
              ]} />
            </Section>
          </div>
        )}
      </DockBody>
    </Dock>
  )

  // ============= RENDER =============

  return (
    <Zone dock={dock} testId="templates-zone" after={<>
      {menuOpen && open && <CertMenu title={t('templates.module.actionsTitle')} name={tplName(open)} items={menuItems} onClose={() => setMenuOpen(false)} />}
      {dialogs}
    </>}>
      <PageHead title={t('common.templates')} total={t('templates.module.unit', { count: templates.length })} intent={t('shell.moduleDesc.templates')}
        actions={write && <>
          <Btn tone="quiet" icon="upload" id="template-import" write onClick={() => setShowImportModal(true)}>{t('common.import')}</Btn>
          <PhoneMoreActions title={t('common.templates')} items={[{ id: 'import', icon: 'upload', label: t('common.import'), write: true, onClick: () => setShowImportModal(true) }]} />
          <Btn tone="primary" icon="plus" id="template-new" onClick={create.onClick}>{create.label}</Btn>
        </>} />
      <ListView label={t('common.templates')} caption={t('templates.module.caption')} icon="template" list={tplList} loading={loading}
        toolbar={(
          <Toolbar>
            <SearchField id="template-search" name="q" label={t('templates.searchPlaceholder')} placeholder={t('templates.searchPlaceholder')} value={query} onChange={setQuery} />
            <FilterChips views={views} active={active} onChange={setState} label={t('templates.module.filterByState')} />
            <FilterSelect id="template-source" label={t('templates.source')} value={source} onChange={setSource}
              options={[{ value: '', label: t('templates.allSources') }, { value: 'system', label: t('templates.system') }, { value: 'custom', label: t('templates.custom') }]} />
          </Toolbar>
        )}
        title={(tpl) => tplName(tpl) || t('common.unnamed')} status={tplPill} openedId={open?.id} onOpen={openTemplate}
        nameSort="name"
        // No long free text: the name takes the room left
        columns={[
          { id: 'source', label: t('templates.source'), cell: tplSource, kind: 'fit', priority: 3, sort: 'source' },
          { id: 'validity', label: t('common.validity'), cell: tplValidity, kind: 'number', priority: 3, sort: 'validity_days' },
          { id: 'key', label: t('common.key'), labelFull: t('templates.module.defaultKey'), cell: tplKey, kind: 'fit', priority: 3, sort: 'key' },
          { id: 'uses', label: t('templates.module.uses'), cell: tplUses, kind: 'number', priority: 3, sort: 'usage_count' },
          { status: true, sort: 'state' },
        ]}
        error={loadError && (
          <LoadError id="templates" title={t('messages.errors.loadFailed.templates')} onRetry={loadData} journal={hasPermission?.('read:audit') ? '/audit' : undefined}
            cause={<LoadCause error={{ status: loadError.status, request: loadError.status && 'GET /api/v2/templates', message: loadError.message }} />} />
        )}
        empty={narrowed && templates.length ? (
          <NoMatch title={t('table.noResults')} text={t('table.adjustFilters')} resetLabel={t('table.clearFilters')}
            onReset={() => { setQuery(''); setSource(''); setState('') }} />
        ) : (
          <EmptyBlock id="templates" icon="template" title={t('templates.noTemplates')} text={t('templates.noTemplatesDescription')} action={create} />
        )}
        footer={{ range: t('templates.module.range', tplList.counts(templates.length)) }} />
    </Zone>
  )
}

// ============= TEMPLATE FORM =============

const TEMPLATE_TYPE_OPTIONS = [
  'web_server', 'email', 'vpn_server', 'vpn_client',
  'code_signing', 'client_auth', 'ocsp_signing', 'smartcard_logon', 'custom'
]
const DIGEST_OPTIONS = ['sha256', 'sha384', 'sha512']
// The digest is the issuing CA's signing hash, whatever the leaf key: it stays editable even for an ML-DSA or EdDSA leaf.
const DEFAULT_DIGEST = 'sha256'
const KEY_USAGE_OPTIONS = [
  'digitalSignature', 'keyEncipherment', 'contentCommitment',
  'dataEncipherment', 'keyAgreement'
]
// Eight of the twenty-six purposes the backend resolves by name
// (utils/cert_extensions.EKU_NAMES, served at /api/v2/eku/known, which the
// issue form and the CSR page already read). Hard-coded here, this list made
// timeStamping, msEFS, msDocumentSigning, msRemoteDesktop, the code-signing
// purposes and the rest unreachable from the template editor although the
// server accepts every one of them. Kept only as the answer for a browser
// that cannot reach the catalog.
const EXT_KEY_USAGE_FALLBACK = [
  'serverAuth', 'clientAuth', 'codeSigning',
  'emailProtection', 'ipsecEndSystem', 'ipsecUser', 'OCSPSigning',
  'msSmartcardLogin'
]
const SAN_TYPE_OPTIONS = ['dns', 'ip', 'email', 'uri', 'upn']
// Reuse the Issue Certificate form's SAN type labels (already in every locale)
const SAN_TYPE_LABEL_KEYS = {
  dns: 'certificates.sanDns',
  ip: 'certificates.sanIp',
  email: 'certificates.sanEmail',
  uri: 'certificates.sanUri',
  upn: 'certificates.sanUpn',
}

// KU/EKU/SAN presets applied when the template type changes (mirrors system templates)
const TYPE_EXTENSION_DEFAULTS = {
  web_server:   { key_usage: ['digitalSignature', 'keyEncipherment'], extended_key_usage: ['serverAuth'], san_types: ['dns', 'ip'] },
  email:        { key_usage: ['digitalSignature', 'keyEncipherment', 'dataEncipherment'], extended_key_usage: ['emailProtection'], san_types: ['email'] },
  vpn_server:   { key_usage: ['digitalSignature', 'keyEncipherment'], extended_key_usage: ['serverAuth', 'ipsecEndSystem'], san_types: ['dns', 'ip'] },
  vpn_client:   { key_usage: ['digitalSignature', 'keyEncipherment'], extended_key_usage: ['clientAuth', 'ipsecUser'], san_types: ['dns', 'email', 'upn'] },
  code_signing: { key_usage: ['digitalSignature'], extended_key_usage: ['codeSigning'], san_types: [] },
  client_auth:  { key_usage: ['digitalSignature', 'keyEncipherment'], extended_key_usage: ['clientAuth'], san_types: ['dns', 'email', 'upn'] },
  ocsp_signing: { key_usage: ['digitalSignature'], extended_key_usage: ['OCSPSigning'], san_types: [] },
  smartcard_logon: { key_usage: ['digitalSignature', 'keyEncipherment'], extended_key_usage: ['clientAuth', 'msSmartcardLogin'], san_types: ['upn', 'email'] },
}

function buildInitialState(template) {
  if (!template) {
    return {
      name: '', description: '', template_type: 'web_server',
      key_type: '', digest: DEFAULT_DIGEST,
      validity: daysDuration(VALIDITY.TEMPLATE_DEFAULT_DAYS),
      no_expiry: false,
      subject: { C: '', ST: '', L: '', O: '', OU: '', CN: '', emailAddress: '' },
      key_usage: ['digitalSignature', 'keyEncipherment'],
      extended_key_usage: ['serverAuth'],
      san_types: ['dns', 'ip'],
      enforce_san_types: true,
      ad_derived_subject: false,
      autoenroll_enabled: false,
      allowed_ad_group: '',
      pinned_subject_fields: { O: '', OU: '', C: '', ST: '', L: '' },
      subject_cn_pattern: '',
      subject_cn_keep_path: false,
      qc: emptyQcForm(),
      policy_oids: '',
      custom_extensions: []
    }
  }
  const dn = template.dn_template || {}
  const ext = template.extensions_template || {}
  const pinned = template.pinned_subject_fields || {}
  return {
    name: template.name || '',
    description: template.description || '',
    template_type: template.template_type || 'web_server',
    key_type: template.key_type || '',
    digest: template.digest || DEFAULT_DIGEST,
    validity: durationFromStored(template.validity_days || VALIDITY.TEMPLATE_DEFAULT_DAYS, template.validity_seconds),
    no_expiry: template.no_expiry === true,
    subject: {
      C: dn.C || '', ST: dn.ST || '', L: dn.L || '',
      O: dn.O || '', OU: dn.OU || '', CN: dn.CN || '',
      emailAddress: dn.emailAddress || ''
    },
    key_usage: ext.key_usage || [],
    extended_key_usage: ext.extended_key_usage || [],
    san_types: ext.san_types || [],
    // Off for templates older than the switch: a duplicate or an edit keeps it
    enforce_san_types: template.enforce_san_types ?? true,
    ad_derived_subject: template.ad_derived_subject || false,
    autoenroll_enabled: template.autoenroll_enabled || false,
    allowed_ad_group: template.allowed_ad_group || '',
    pinned_subject_fields: {
      O: pinned.O || '', OU: pinned.OU || '', C: pinned.C || '',
      ST: pinned.ST || '', L: pinned.L || ''
    },
    subject_cn_pattern: template.subject_cn_pattern || '',
    subject_cn_keep_path: template.subject_cn_keep_path || false,
    qc: qcFormFromStored(ext.qc_statements),
    policy_oids: Array.isArray(ext.certificate_policies) ? ext.certificate_policies.join('\n') : '',
    custom_extensions: rowsFromStored(template.custom_extensions)
  }
}

function StoredExtensionsError({ error }) {
  const { t } = useTranslation()
  if (!error) return null
  return (
    <p className="notice warn" role="alert" data-testid="custom-extensions-stored-error" style={{ margin: '4px 0' }}>
      <Icon name="warning" />
      <span>{t('customExtensions.storedInvalid')} <span className="mono" style={{ overflowWrap: 'anywhere' }}>{error}</span></span>
    </p>
  )
}

/** CA/Browser Forum validation type: read from the policy OIDs and written back to them, never refused here. */
function ValidationTypeFields({ formData, set }) {
  const { t } = useTranslation()
  const type = validationTypeOf(formData.policy_oids)
  const options = [
    { value: '', label: t('templates.validation.none') },
    ...VALIDATION_TYPES.map((v) => ({ value: v.key, label: t(`templates.validation.types.${v.key}`) })),
    ...(type === 'conflict' ? [{ value: 'conflict', label: t('templates.validation.conflictOption'), disabled: true }] : []),
  ]
  // UCM asserts a compliance it does not check: that stays in view
  const head = sectionHint({ id: 'tpl-validation', legend: t('templates.validation.title'), hint: t('templates.validation.notice'), hintMode: 'inline' })
  return (
    <fieldset className="field full" data-testid="tpl-validation-type" {...head.props}>
      {head.legend}{head.intro}
      <div className="form-fields">
        <Select id="tpl-validation-type" label={t('templates.validation.type')} value={type} options={options}
          onChange={(val) => set('policy_oids', withValidationType(formData.policy_oids, val))} />
      </div>
      {type === 'conflict' && (
        <p className="notice warn" role="alert" data-testid="tpl-validation-conflict" style={{ margin: '4px 0' }}>
          <Icon name="warning" /><span>{t('templates.validation.conflict')}</span>
        </p>
      )}
      {type && type !== 'conflict' && (
        <p className="notice" style={{ margin: '4px 0' }}><Icon name="policy" /><span>{t(`templates.validation.notices.${type}`)}</span></p>
      )}
      {type && !formData.extended_key_usage.includes('serverAuth') && (
        <p className="notice warn" style={{ margin: '4px 0' }}><Icon name="warning" /><span>{t('templates.validation.noServerAuth')}</span></p>
      )}
      <small>{t('templates.validation.lint')}</small>
    </fieldset>
  )
}

function CnPatternFields({ formData, set }) {
  const { t } = useTranslation()
  const source = cnPatternSource(formData.template_type, formData.ad_derived_subject)
  const nonUnique = cnPatternNonUnique(formData.subject_cn_pattern)
  // Braces go in as values: i18next reads {{x}} in a string as its own variable
  const hint = t('templates.cnPatternDescription', { open: '{{', close: '}}' })
  const tip = hintAsTip(hint)
  return (
    <div className="field full" data-testid="cn-pattern">
      <WithTip tip={tip} id="hint-tpl-cn-pattern" label={t('templates.cnPattern')} hint={hint}><label htmlFor="tpl-cn-pattern">{t('templates.cnPattern')}</label></WithTip>
      <input id="tpl-cn-pattern" value={formData.subject_cn_pattern} onChange={(e) => set('subject_cn_pattern', e.target.value)} placeholder="{hostname}-WiFi"
        maxLength={255} autoComplete="off" spellCheck="false" aria-describedby="hint-tpl-cn-pattern" />
      {!tip && <small id="hint-tpl-cn-pattern">{hint}</small>}
      {source === 'request' ? (
        <small data-testid="cn-pattern-unavailable">{t('templates.cnPatternUnavailable')}</small>
      ) : (
        <small data-testid="cn-pattern-variables">
          {t('templates.cnPatternVariables')}{' '}
          <span className="mono">{CN_PATTERN_VARIABLES[source].map(v => `{${v}}`).join(' ')}</span>
        </small>
      )}
      {nonUnique.length > 0 && (
        <small className="brainpool" role="note" data-testid="cn-pattern-non-unique">
          <Icon name="warning" /><span>{t('templates.cnPatternNotUnique', { variables: nonUnique.join(', ') })}</span>
        </small>
      )}
      <ToggleSwitch checked={formData.subject_cn_keep_path} onChange={(v) => set('subject_cn_keep_path', v)}
        label={t('templates.cnPatternKeepPath')} description={t('templates.cnPatternKeepPathDescription')} />
    </div>
  )
}

export function TemplateForm({ template, onSubmit, onCancel }) {
  const { t } = useTranslation()
  const [formData, setFormData] = useState(() => buildInitialState(template))
  const [loading, setLoading] = useState(false)
  const [ekuOptions, setEkuOptions] = useState(EXT_KEY_USAGE_FALLBACK)
  const platform = useKeyPlatform()
  // The key already on the template stays listed, so FIPS mode or a key not generated yet never blanks the field.
  // ML-DSA is offered: the digest is the issuing CA's signing hash, not the leaf key's.
  // An empty key type means the server default, which the backend resolves and stores when the template is created
  const keyTypeOptions = useMemo(() => [
    // Only a template without a key can stay on the default: an update cannot unset a stored key
    ...(template?.id && template.key_type ? [] : [{ value: '', label: t('templates.keyServerDefault') }]),
    ...groupedOptions(
      KEY_ALGORITHMS.filter(a => (a.generate && isUsable(a, platform)) || a.label === formData.key_type),
      t, a => a.label),
  ], [platform, t, formData.key_type, template?.id, template?.key_type])

  useEffect(() => {
    let cancelled = false
    ekuService.getKnown()
      .then((resp) => {
        const names = (resp?.data?.ekus || resp?.ekus || [])
          .map((e) => e.name)
          .filter(Boolean)
        if (!cancelled && names.length) setEkuOptions(names)
      })
      .catch(() => { /* the fallback list still lets a template be saved */ })
    return () => { cancelled = true }
  }, [])

  useEffect(() => {
    setFormData(buildInitialState(template))
  }, [template])

  const set = (field, value) => setFormData(p => ({ ...p, [field]: value }))
  const updateSubject = (field, value) =>
    setFormData(p => ({ ...p, subject: { ...p.subject, [field]: value } }))
  const updatePinned = (field, value) =>
    setFormData(p => ({ ...p, pinned_subject_fields: { ...p.pinned_subject_fields, [field]: value } }))

  const setQc = (field, value) => setFormData(p => ({ ...p, qc: { ...p.qc, [field]: value } }))
  const updatePds = (i, field, value) => setFormData(p => ({
    ...p, qc: { ...p.qc, pds: p.qc.pds.map((e, j) => (j === i ? { ...e, [field]: value } : e)) }
  }))
  const addPolicyPreset = (oid) => setFormData(p => ({
    ...p, policy_oids: parsePolicyOids(p.policy_oids).includes(oid) ? p.policy_oids : [...parsePolicyOids(p.policy_oids), oid].join('\n')
  }))

  const toggleCheckbox = (field, item) => {
    setFormData(p => {
      const arr = p[field]
      return { ...p, [field]: arr.includes(item) ? arr.filter(v => v !== item) : [...arr, item] }
    })
  }

  const customExt = customExtensionsPayload(formData.custom_extensions)

  const handleSubmit = async (e) => {
    e.preventDefault()
    if (!formData.name.trim() || !customExt.valid || (!formData.no_expiry && durationProblem(formData.validity))) return
    setLoading(true)
    try {
      await onSubmit({
        name: formData.name,
        description: formData.description,
        template_type: formData.template_type,
        ...(formData.key_type ? { key_type: formData.key_type } : {}),
        digest: formData.digest,
        // Whole days clear the exact seconds a shorter duration stored; any other unit sends them
        ...(formData.no_expiry ? {} : formData.validity.unit === 'days'
          ? { ...durationBody(formData.validity), validity_seconds: null } : durationBody(formData.validity)),
        no_expiry: formData.no_expiry,
        dn_template: { ...formData.subject },
        extensions_template: buildExtensionsTemplate(template?.extensions_template, formData),
        enforce_san_types: formData.enforce_san_types,
        ad_derived_subject: formData.ad_derived_subject,
        autoenroll_enabled: formData.autoenroll_enabled,
        allowed_ad_group: formData.allowed_ad_group.trim(),
        pinned_subject_fields: Object.fromEntries(
          Object.entries(formData.pinned_subject_fields)
            .map(([k, v]) => [k, v.trim()])
            .filter(([, v]) => v)
        ),
        subject_cn_pattern: formData.subject_cn_pattern.trim() || null,
        subject_cn_keep_path: formData.subject_cn_keep_path,
        custom_extensions: customExt.entries
      })
    } finally {
      setLoading(false)
    }
  }

  const checkLine = (checked, onChange, label, description, hintMode) => (
    <ToggleSwitch checked={checked} onChange={onChange} label={label} description={description} hintMode={hintMode} />
  )
  const checkGrid = (field, items, labelOf = (v) => v) => (
    <div className="choice-grid">
      {items.map(item => (
        <label key={item} className="checkbox-line">
          <input type="checkbox" checked={formData[field].includes(item)} onChange={() => toggleCheckbox(field, item)} />
          {labelOf(item)}
        </label>
      ))}
    </div>
  )

  // Each section's introduction: under its legend when short, in the « ? » beside it when long
  const pinned = sectionHint({ id: 'tpl-pinned', legend: t('templates.pinnedSubjectFields'), hint: t('templates.pinnedSubjectFieldsDescription') })
  const sanHead = sectionHint({ id: 'tpl-san', legend: t('common.subjectAltNames'), hint: t('templates.sanTypesHint') })
  const qcHead = sectionHint({ id: 'tpl-qc', legend: t('templates.qc.title'), hint: t('templates.qc.hint') })
  const pdsHead = sectionHint({ id: 'tpl-pds', legend: t('templates.qc.pds'), hint: t('templates.qc.pdsHint') })
  return (
    <form className="template-form" onSubmit={handleSubmit}>
      <div className="form-fields">
        <Input id="tpl-name" label={t('templates.templateName')} value={formData.name} onChange={(e) => set('name', e.target.value)}
          placeholder={t('templates.namePlaceholder')} required data-autofocus="" />
        <Select id="tpl-type" label={t('templates.templateType')} value={formData.template_type}
          onChange={(val) => setFormData(p => ({ ...p, template_type: val, ...(TYPE_EXTENSION_DEFAULTS[val] || {}) }))}
          options={TEMPLATE_TYPE_OPTIONS.map(v => ({ value: v, label: v.replace(/_/g, ' ').replace(/\b\w/g, c => c.toUpperCase()) }))} />
        <Textarea id="tpl-description" label={t('common.description')} value={formData.description} onChange={(e) => set('description', e.target.value)}
          placeholder={t('templates.descriptionPlaceholder')} rows={2} />

        {/* Key Settings */}
        <fieldset className="field full">
          <legend>{t('templates.keySettings')}</legend>
          <div className="form-fields">
            <Select id="tpl-key" label={t('common.keyType')} value={formData.key_type} onChange={(val) => set('key_type', val)} options={keyTypeOptions}
              after={<BrainpoolNotice atelier label={formData.key_type} />} />
            <Select id="tpl-digest" label={t('common.digest')} value={formData.digest} onChange={(val) => set('digest', val)}
              options={DIGEST_OPTIONS.map(v => ({ value: v, label: signatureHashName(v) }))} />
          </div>
        </fieldset>

        {/* Validity */}
        {!formData.no_expiry && (
          <DurationField id="tpl-validity" label={t('templates.defaultValidity')} value={formData.validity}
            onChange={(v) => set('validity', v)} hint={t('templates.maxValidityHint')}
            error={durationErrorText(formData.validity, t) || undefined} />
        )}
        {/* Without expiry (#497): under a CA without expiry only, never for a protocol profile */}
        <label className="checkbox-line field full" htmlFor="tpl-no-expiry">
          <input id="tpl-no-expiry" type="checkbox" checked={formData.no_expiry} aria-describedby="hint-tpl-no-expiry"
            onChange={(e) => set('no_expiry', e.target.checked)} />
          <span>{t('common.noExpiryOption')}</span>
        </label>
        <small id="hint-tpl-no-expiry" className="field full">{t('templates.noExpiryHint')}</small>

        {/* Subject Template */}
        <fieldset className="field full">
          <legend>{t('templates.subjectTemplate')}</legend>
          <div className="subject-grid">
            <Input id="tpl-c" label={dnLabel(t, 'country')} value={formData.subject.C} onChange={(e) => updateSubject('C', e.target.value)} placeholder={t('common.countryPlaceholder')} />
            <Input id="tpl-st" label={dnLabel(t, 'state')} value={formData.subject.ST} onChange={(e) => updateSubject('ST', e.target.value)} placeholder={t('common.statePlaceholder')} />
            <Input id="tpl-l" label={dnLabel(t, 'locality')} value={formData.subject.L} onChange={(e) => updateSubject('L', e.target.value)} placeholder={t('cas.localityPlaceholder')} />
            <Input id="tpl-o" label={dnLabel(t, 'organization')} value={formData.subject.O} onChange={(e) => updateSubject('O', e.target.value)} placeholder={t('templates.orgPlaceholder')} />
            <Input id="tpl-ou" label={dnLabel(t, 'orgUnit')} value={formData.subject.OU} onChange={(e) => updateSubject('OU', e.target.value)} placeholder={t('csrs.departmentPlaceholder')} />
            <Input id="tpl-cn" label={dnLabel(t, 'commonName')} value={formData.subject.CN} onChange={(e) => updateSubject('CN', e.target.value)} placeholder={t('templates.cnPlaceholder')} />
            {/* Not type="email": copies of built-in templates hold the {email} placeholder */}
            <Input id="tpl-email" label={t('common.email')} full value={formData.subject.emailAddress} onChange={(e) => updateSubject('emailAddress', e.target.value)} placeholder={t('certificates.emailPlaceholder')} />
          </div>
          {checkLine(formData.ad_derived_subject, (v) => set('ad_derived_subject', v), t('templates.adDerivedSubject'), t('templates.adDerivedSubjectDescription'))}
          <CnPatternFields formData={formData} set={set} />
        </fieldset>

        {/* Enrollment */}
        <fieldset className="field full">
          <legend>{t('templates.enrollment')}</legend>
          {checkLine(formData.autoenroll_enabled, (v) => set('autoenroll_enabled', v), t('templates.autoenrollEnabled'), t('templates.autoenrollEnabledDescription'))}
          <Input id="tpl-ad-group" label={t('templates.allowedAdGroup')} value={formData.allowed_ad_group} onChange={(e) => set('allowed_ad_group', e.target.value)}
            placeholder={t('templates.allowedAdGroupPlaceholder')} helperText={t('templates.allowedAdGroupDescription')} />
          <fieldset className="field full" {...pinned.props}>
            {pinned.legend}{pinned.intro}
            <div className="subject-grid">
              <Input id="tpl-pin-c" label={t('templates.pinnedField', { field: dnLabel(t, 'country') })} value={formData.pinned_subject_fields.C} onChange={(e) => updatePinned('C', e.target.value)} placeholder={t('common.countryPlaceholder')} />
              <Input id="tpl-pin-st" label={t('templates.pinnedField', { field: dnLabel(t, 'state') })} value={formData.pinned_subject_fields.ST} onChange={(e) => updatePinned('ST', e.target.value)} placeholder={t('common.statePlaceholder')} />
              <Input id="tpl-pin-l" label={t('templates.pinnedField', { field: dnLabel(t, 'locality') })} value={formData.pinned_subject_fields.L} onChange={(e) => updatePinned('L', e.target.value)} placeholder={t('cas.localityPlaceholder')} />
              <Input id="tpl-pin-o" label={t('templates.pinnedField', { field: dnLabel(t, 'organization') })} value={formData.pinned_subject_fields.O} onChange={(e) => updatePinned('O', e.target.value)} placeholder={t('templates.orgPlaceholder')} />
              <Input id="tpl-pin-ou" label={t('templates.pinnedField', { field: dnLabel(t, 'orgUnit') })} value={formData.pinned_subject_fields.OU} onChange={(e) => updatePinned('OU', e.target.value)} placeholder={t('csrs.departmentPlaceholder')} />
            </div>
          </fieldset>
        </fieldset>

        {/* Extensions */}
        <fieldset className="field full">
          <legend>{t('templates.extensions')}</legend>
          <fieldset className="field full">
            <legend>{t('common.keyUsage')}</legend>
            {checkGrid('key_usage', KEY_USAGE_OPTIONS)}
          </fieldset>
          <fieldset className="field full">
            <legend>{t('common.extKeyUsage')}</legend>
            {checkGrid('extended_key_usage', ekuOptions)}
          </fieldset>
          <fieldset className="field full" {...sanHead.props}>
            {sanHead.legend}
            {checkGrid('san_types', SAN_TYPE_OPTIONS, (st) => t(SAN_TYPE_LABEL_KEYS[st], st.toUpperCase()))}
            {sanHead.intro}
            {/* What it refuses stays in view */}
            {checkLine(formData.enforce_san_types, (v) => set('enforce_san_types', v), t('templates.enforceSanTypes'), t('templates.enforceSanTypesDescription'), 'inline')}
          </fieldset>
        </fieldset>

        {/* CA/Browser Forum validation type (#477), apart from the eIDAS block */}
        <ValidationTypeFields formData={formData} set={set} />

        {/* qcStatements + policy OIDs */}
        <fieldset className="field full" {...qcHead.props}>
          {qcHead.legend}{qcHead.intro}
          <p className="notice warn" style={{ margin: '4px 0' }}><Icon name="warning" /><span>{t('templates.qc.legalWarning')}</span></p>
          <div className="choice-grid">
            <label className="checkbox-line">
              <input type="checkbox" checked={formData.qc.compliance} onChange={(e) => setQc('compliance', e.target.checked)} />
              {t('templates.qc.compliance')}
            </label>
            <label className="checkbox-line">
              <input type="checkbox" checked={formData.qc.sscd} onChange={(e) => setQc('sscd', e.target.checked)} />
              {t('templates.qc.sscd')}
            </label>
          </div>
          <div className="form-fields">
            <Select id="tpl-qc-type" label={t('templates.qc.type')} value={formData.qc.type} onChange={(val) => setQc('type', val)}
              options={[{ value: '', label: t('templates.qc.none') }, ...QC_TYPES.map(v => ({ value: v, label: t(`templates.qc.types.${v}`) }))]} />
            <Select id="tpl-qc-semantics" label={t('templates.qc.semantics')} value={formData.qc.semantics} onChange={(val) => setQc('semantics', val)}
              options={[{ value: '', label: t('templates.qc.none') }, ...QC_SEMANTICS.map(v => ({ value: v, label: t(`templates.qc.semanticsValues.${v}`) }))]} />
            <Input id="tpl-qc-cc" label={t('templates.qc.ccLegislation')} value={formData.qc.cc_legislation} onChange={(e) => setQc('cc_legislation', e.target.value)}
              placeholder="FR, DE" helperText={t('templates.qc.ccLegislationHint')} />
            <Input id="tpl-qc-retention" label={t('templates.qc.retentionPeriod')} type="number" min="1" value={formData.qc.retention_period}
              onChange={(e) => setQc('retention_period', e.target.value)} />
          </div>
          <fieldset className="field full">
            <legend>{t('templates.qc.limitValue')}</legend>
            <div className="subject-grid">
              <Input id="tpl-qc-currency" label={t('templates.qc.limitCurrency')} value={formData.qc.limit_currency} onChange={(e) => setQc('limit_currency', e.target.value)} placeholder="EUR" />
              <Input id="tpl-qc-amount" label={t('templates.qc.limitAmount')} type="number" value={formData.qc.limit_amount} onChange={(e) => setQc('limit_amount', e.target.value)} />
              <Input id="tpl-qc-exponent" label={t('templates.qc.limitExponent')} type="number" value={formData.qc.limit_exponent} onChange={(e) => setQc('limit_exponent', e.target.value)} />
            </div>
          </fieldset>
          <fieldset className="field full" {...pdsHead.props}>
            {pdsHead.legend}{pdsHead.intro}
            <div className="row-list">
              {formData.qc.pds.map((entry, i) => (
                <div key={i} className="ext-row">
                  <label className="sr-only" htmlFor={`tpl-pds-url-${i}`}>{t('templates.qc.pdsUrl')}</label>
                  <input id={`tpl-pds-url-${i}`} value={entry.url} onChange={(e) => updatePds(i, 'url', e.target.value)} placeholder="https://example.com/pds_en.pdf" autoComplete="off" spellCheck="false" />
                  <label className="sr-only" htmlFor={`tpl-pds-lang-${i}`}>{t('templates.qc.pdsLanguage')}</label>
                  <input id={`tpl-pds-lang-${i}`} value={entry.language} onChange={(e) => updatePds(i, 'language', e.target.value)} placeholder="en" maxLength={2} autoComplete="off" />
                  <button type="button" className="icon-btn" aria-label={t('common.remove')} title={t('common.remove')}
                    onClick={() => setQc('pds', formData.qc.pds.filter((_, j) => j !== i))}>
                    <Icon name="close" />
                  </button>
                </div>
              ))}
            </div>
            <button type="button" className="btn quiet add-row" onClick={() => setQc('pds', [...formData.qc.pds, { url: '', language: 'en' }])}>
              <Icon name="plus" />{t('templates.qc.addPds')}
            </button>
          </fieldset>
          <Textarea id="tpl-policy-oids" label={t('templates.qc.policyOids')} value={formData.policy_oids} onChange={(e) => set('policy_oids', e.target.value)}
            placeholder="0.4.0.194112.1.2" rows={2} helperText={t('templates.qc.policyOidsHint')}
            after={(
              <div className="actions">
                {ETSI_POLICY_PRESETS.map(pr => (
                  <button key={pr.oid} type="button" className="btn" onClick={() => addPolicyPreset(pr.oid)} title={pr.oid}>{pr.label}</button>
                ))}
              </div>
            )} />
        </fieldset>

        {/* Custom extensions (#437) */}
        <CustomExtensionsEditor rows={formData.custom_extensions} onChange={(rows) => set('custom_extensions', rows)}
          before={<StoredExtensionsError error={template?.custom_extensions_error} />} />
      </div>

      <div className="modal-actions">
        <button type="button" className="btn" data-action="close-modal" onClick={onCancel} disabled={loading || undefined}>{t('common.cancel')}</button>
        <button type="submit" className="btn primary" disabled={loading || !formData.name.trim() || !customExt.valid || undefined}>
          {/* A seed without an id (template from a certificate) creates */}
          {loading ? t('common.saving') : (template?.id ? t('common.update') : t('common.create'))}
        </button>
      </div>
    </form>
  )
}
