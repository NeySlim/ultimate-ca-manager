/**
 * Appearance and language of this browser: theme family and mode as the mockup's segmented
 * choices, the desktop layout as a check line, the language, and what is in force; then the
 * instance's default theme, which an account without a choice and the sign-in page take (#485).
 */
import { useTranslation } from 'react-i18next'
import { Facts } from '../../components/atelier'
import { Select, ToggleSwitch, SegmentedField } from '../../components/atelier/Form'
import { SettingsGroup } from '../../components/atelier/SettingsView'
import { Icon } from '../../components/atelier/Icon'
import { chooseLanguage } from '../../lib/chooseLanguage'
import { languages } from '../../i18n'
import { useMobile } from '../../contexts'
import { useTheme } from '../../contexts/ThemeContext'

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

// The draft is the page's: it counts in the save bar and goes out with its save; read without
// read:settings, the public default of the theme context is shown, not changed
function InstanceThemeSettings({ canWrite, settings, updateSetting }) {
  const { t } = useTranslation()
  const { themeFamilies, themes, instanceTheme } = useTheme()
  const readable = typeof settings?.instance_theme_family === 'string' && typeof settings?.instance_theme_mode === 'string'
  const value = readable ? { family: settings.instance_theme_family, mode: settings.instance_theme_mode } : instanceTheme
  const writable = readable && typeof updateSetting === 'function' && typeof canWrite === 'function' && canWrite('settings')

  const modeOptions = ['system', 'dark', 'light'].map((m) => ({ value: m, label: t(`shell.theme.${m}`) }))
  const family = themeFamilies[value.family]
  return (
    <SettingsGroup legend={t('settings.instanceTheme.title')} hint={t('settings.instanceTheme.hint')} data-testid="instance-theme">
      <Select id="set-instance_theme_family" label={t('settings.instanceTheme.family')} value={value.family} disabled={!writable}
        options={themes.map((th) => ({ value: th.id, label: t(th.nameKey) }))}
        onChange={(v) => updateSetting('instance_theme_family', v)} />
      <SegmentedField id="set-instance_theme_mode" label={t('settings.instanceTheme.mode')} options={modeOptions} disabled={!writable}
        pressed={(m) => value.mode === m} onPick={(m) => updateSetting('instance_theme_mode', m)} />
      <div className="field full">
        <span>{t('settings.preview')}</span>
        <ThemePreview family={family} mode={value.mode}
          label={`${t(family?.nameKey)}, ${t(`shell.theme.${value.mode}`).toLowerCase()}`} />
      </div>
    </SettingsGroup>
  )
}

export default function AppearanceSettings({ canWrite, settings, updateSetting }) {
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

      <InstanceThemeSettings canWrite={canWrite} settings={settings} updateSetting={updateSetting} />
    </>
  )
}
