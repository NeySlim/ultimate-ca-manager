import { UpdateChecker } from '../../components/UpdateChecker'
import AboutSection from './AboutSection'
import AutoUpdateSettings from './AutoUpdateSettings'

export default function UpdatesSection() {
  return (
    <>
      <UpdateChecker />
      <AutoUpdateSettings />
      <AboutSection />
    </>
  )
}
