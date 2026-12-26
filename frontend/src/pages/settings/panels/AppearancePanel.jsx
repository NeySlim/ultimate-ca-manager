import { usePermission } from '../../../hooks'
import { useSettingsDraft } from '../useSettingsDraft'
import AppearanceSettings from '../AppearanceSettings'
import SectionWait from '../SectionWait'

export default function AppearancePanel() {
  const { canWrite } = usePermission()
  const { settings, error, load, update } = useSettingsDraft()
  if (!settings) return <SectionWait error={error} onRetry={load} />
  return <AppearanceSettings canWrite={canWrite} settings={settings} updateSetting={update} />
}
