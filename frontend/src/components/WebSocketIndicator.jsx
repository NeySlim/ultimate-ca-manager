/**
 * The live connection, in the foot of the side menu: drawn only while it is lost, its state in words for assistive
 * technology and as a tooltip, a click reconnecting.
 */
import { useTranslation } from 'react-i18next'
import { useWebSocket, ConnectionState } from '../hooks/useWebSocket'
import { Icon } from './atelier/Icon'

export function WebSocketIndicator() {
  const { connectionState, connect } = useWebSocket({ showToasts: false })
  const { t } = useTranslation()
  if (connectionState !== ConnectionState.ERROR) return null
  const label = t('websocket.status.error')
  return (
    <button type="button" className="icon-btn quiet ws-lost" id="ws-button" aria-label={label} title={label} onClick={() => connect()}>
      <Icon name="plug" />
    </button>
  )
}

export default WebSocketIndicator
