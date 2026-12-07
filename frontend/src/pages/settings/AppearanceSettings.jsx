/**
 * Appearance and language of this browser: theme family and mode as the mockup's segmented
 * choices, the desktop layout as a check line, the language, and what is in force; then the
 * instance's default theme, which an account without a choice and the sign-in page take (#485).
 */
import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Facts } from '../../components/atelier'
import { Select, ToggleSwitch, SegmentedField } from '../../components/atelier/Form'
import { SettingsGroup } from '../../components/atelier/SettingsView'
import { Icon } from '../../components/atelier/Icon'
import { chooseLanguage } from '../../lib/chooseLanguage'
import { languages } from '../../i18n'
import { useMobile, useNotification } from '../../contexts'
import { useTheme } from '../../contexts/ThemeContext'
import { settingsService } from '../../services'

const INSTANCE = 'instance'

/** The family's surface and accent in each mode the default shows: both halves for System. */
function ThemePreview({ family, mode, label }) {
  const modes = mode === 'system' ? ['dark', 'light'] : [mode]
  return (
    <div className="theme-preview" role="img" aria-label={label} data-theme-preview={family?.id}>
      {modes.map((m) => (
        <span key={m} className="theme-preview-half" data-mode-preview={m} style={{ background: family?.swatch[m].surface }}>
          <i style={{ background: family?.swatch[m].accent }} />
          <i style={{ background: family?.swatch[m].accent }} />
        </span>
      ))}
    </div>
  )
}

function InstanceThemeSettings({ canWrite }) {
  const { t } = useTranslation()
  const { themes, themeFamilies, instanceTheme, setInstanceTheme } = useTheme()
  const { showSuccess, showError } = useNotification()
  const [draft, setDraft] = useState(instanceTheme)
  const [busy, setBusy] = useState(false)
  // A choice made before the read arrives is kept
  const touched = useRef(false)
  const edit = (change) => { touched.current = true; setDraft((d) => ({ ...d, ...change })) }
  const writable = typeof canWrite === 'function' && canWrite('settings')
  // The saved value read with the settings, so the screen never shows a cached default as saved
  useEffect(() => {
    let live = true
    Promise.resolve().then(() => settingsService.getAll({ reuse: true })).then((res) => {
      const family = res?.data?.instance_theme_family
      const mode = res?.data?.instance_theme_mode
      if (live && family && mode) {
        setInstanceTheme({ family, mode })
        if (!touched.current) setDraft({ family, mode })
      }
    }).catch(() => {})
    return () => { live = false }
  }, [setInstanceTheme])

  const modeOptions = ['system', 'dark', 'light'].map((value) => ({ value, label: t(`shell.theme.${value}`) }))
  const changed = draft.family !== instanceTheme.family || draft.mode !== instanceTheme.mode
  const family = themeFamilies[draft.family]
  const save = async () => {
    setBusy(true)
    try {
      await settingsService.updateBulk({ instance_theme_family: draft.family, instance_theme_mode: draft.mode })
      setInstanceTheme(draft)
      showSuccess(t('settings.instanceTheme.saved'))
    } catch (e) {
      showError(e.message || t('messages.errors.updateFailed.settings'))
    } finally {
      setBusy(false)
    }
  }

  return (
    <SettingsGroup legend={t('settings.instanceTheme.title')} hint={t('settings.instanceTheme.hint')} data-testid="instance-theme">
      <Select id="set-instance_theme_family" label={t('settings.instanceTheme.family')} value={draft.family} disabled={!writable}
        options={themes.map((th) => ({ value: th.id, label: t(th.nameKey) }))}
        onChange={(value) => edit({ family: value })} />
      <SegmentedField id="set-instance_theme_mode" label={t('settings.instanceTheme.mode')} options={modeOptions} disabled={!writable}
        pressed={(value) => draft.mode === value} onPick={(value) => edit({ mode: value })} />
      <div className="field full">
        <span>{t('settings.preview')}</span>
        <ThemePreview family={family} mode={draft.mode}
          label={`${t(family?.nameKey)}, ${t(`shell.theme.${draft.mode}`).toLowerCase()}`} />
      </div>
      {writable && (
        <div className="field full">
          <div className="actions">
            <button type="button" className="btn primary" id="save-instance-theme" disabled={!changed || busy || undefined} onClick={save}>
              <Icon name="check" />{t('settings.instanceTheme.save')}
            </button>
          </div>
        </div>
      )}
    </SettingsGroup>
  )
}

export default function AppearanceSettings({ canWrite }) {
  const { t, i18n } = useTranslation()
  const { themeFamily, setThemeFamily, mode, setMode, themes, ownFamily, followInstance } = useTheme()
  const { forceDesktop, setForceDesktop, screenWidth, breakpoints } = useMobile()

  const modeOptions = [
    { value: 'system', label: t('settings.followSystem'), description: t('settings.followSystemDesc') },
    { value: 'light', label: t('settings.light'), description: t('settings.lightDesc') },
    { value: 'dark', label: t('settings.dark'), description: t('settings.darkDesc') },
  ]
  const currentMode = modeOptions.find((o) => o.value === mode)
  const family = themes.find((th) => th.id === themeFamily)
  const following = ownFamily === null

  return (
    <>
      <SettingsGroup legend={t('settings.theme')} hint={t('settings.colorThemeDesc')}>
        {/* The theme's own accent is a value of the theme, shown as its swatch; first, the instance's default */}
        <SegmentedField id="set-theme_family" label={t('settings.colorTheme')}
          options={[
            { value: INSTANCE, label: <><Icon name="server" />{t('shell.theme.instance')}</> },
            ...themes.map((theme) => ({
              value: theme.id,
              label: <><span className="swatch" style={{ background: theme.accent }} aria-hidden="true" />{t(theme.nameKey)}</>,
            })),
          ]}
          pressed={(id) => (id === INSTANCE ? following : !following && themeFamily === id)}
          onPick={(id) => (id === INSTANCE ? followInstance() : setThemeFamily(id))} />
        <SegmentedField id="set-theme_mode" label={t('settings.appearanceMode')} hint={currentMode?.description}
          options={modeOptions} pressed={(value) => mode === value} onPick={setMode} />
      </SettingsGroup>

      <SettingsGroup legend={t('settings.layoutMode')} hint={t('settings.layoutModeDesc')}>
        <ToggleSwitch id="set-force_desktop" checked={forceDesktop} onChange={(on) => setForceDesktop(on)} label={t('settings.forceDesktopLayout')}
          description={forceDesktop
            ? t('settings.desktopLayoutEnabled')
            : t('settings.mobileLayoutActivates', { breakpoint: breakpoints.lg, current: screenWidth })} />
      </SettingsGroup>

      <SettingsGroup legend={t('settings.language')} hint={t('settings.languageDesc')}>
        <Select id="set-language" label={t('settings.interfaceLanguage')} value={i18n.language?.split('-')[0] || 'en'}
          onChange={(code) => chooseLanguage(i18n, code)} options={languages.map((lang) => ({ value: lang.code, label: lang.name }))} />
      </SettingsGroup>

      <SettingsGroup legend={t('settings.preview')} grid={false}>
        <Facts items={[[t('settings.currentSettings'), (
          <>
            {following ? t('settings.instanceTheme.following', { theme: t(family?.nameKey) }) : t(family?.nameKey)}
            {' · '}
            {mode === 'system' ? t('settings.followingSystemPreference') : mode === 'dark' ? t('settings.darkMode') : t('settings.lightMode')}
            {forceDesktop && <>{' · '}{t('settings.desktopForced')}</>}
          </>
        )]]} />
        {forceDesktop && <p className="group-hint">{t('settings.settingSavedInBrowser')}</p>}
      </SettingsGroup>

      <InstanceThemeSettings canWrite={canWrite} />
    </>
  )
}
