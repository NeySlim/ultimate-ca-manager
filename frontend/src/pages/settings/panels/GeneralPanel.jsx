import { useState } from 'react'
import { usePermission } from '../../../hooks'
import { useSettingsDraft } from '../useSettingsDraft'
import GeneralSection from '../GeneralSection'
import SectionWait from '../SectionWait'

export default function GeneralPanel({ hasPermission }) {
  const { canWrite } = usePermission()
  const [savedVersion, setSavedVersion] = useState(0)
  const { settings, error, load, update, store, fieldErrors } = useSettingsDraft({ onSaved: () => setSavedVersion((v) => v + 1) })
  if (!settings) return <SectionWait error={error} onRetry={load} />
  return (
    <GeneralSection settings={settings} fieldErrors={fieldErrors} updateSetting={update} storeSetting={store} canWrite={canWrite}
      hasPermission={hasPermission} savedVersion={savedVersion} />
  )
}
