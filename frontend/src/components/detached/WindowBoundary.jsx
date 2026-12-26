/**
 * A window or dialog whose body fails (its code did not load) says so in place: the console stays.
 * Retry reloads the page, which alone asks again for code an update replaced; the windows come back with it.
 */
import { Component } from 'react'
import { useTranslation } from 'react-i18next'
import { LoadError } from '../atelier/LoadError'

function Failure() {
  const { t } = useTranslation()
  return <LoadError title={t('inspector.loadFailed')} onRetry={() => window.location.reload()} />
}

export class WindowBoundary extends Component {
  state = { failed: false }

  static getDerivedStateFromError() { return { failed: true } }

  componentDidCatch(error) { console.error('Window body:', error) }

  render() { return this.state.failed ? <Failure /> : this.props.children }
}

export default WindowBoundary
