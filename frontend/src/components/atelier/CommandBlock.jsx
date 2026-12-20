/**
 * An exact text to copy (a command, a file, a URL): whole in a `pre` that scrolls sideways inside
 * its frame (code keeps its lines and indentation) or, with `wrap`, goes to the line (a URL); its
 * Copier button named after `label`, shown above it when `showLabel`.
 */
import { useTranslation } from 'react-i18next'
import { useClipboard } from '../../hooks/useClipboard'
import { Btn } from './Btn'
import { useNotificationIfAny } from '../../hooks/useNotificationIfAny'

// Inline, so no stylesheet (a fold's max-height, a code rule) can clip the text or push it out of its frame
const PRE_STYLE = { margin: 0, whiteSpace: 'pre', overflowX: 'auto', minWidth: 0, maxHeight: 'none' }
const WRAP_STYLE = { ...PRE_STYLE, whiteSpace: 'pre-wrap', overflowWrap: 'anywhere', overflowX: 'visible' }

export function CommandBlock({ text, label, showLabel = false, wrap = false, testId }) {
  const { t } = useTranslation()
  const { copy, isCopied } = useClipboard()
  const notify = useNotificationIfAny()
  const value = String(text ?? '')
  return (
    <div className="command-block" style={{ display: 'grid', gap: 7, minWidth: 0 }}>
      {showLabel && <small className="mono">{label}</small>}
      <pre className="code-preview" data-testid={testId} style={wrap ? WRAP_STYLE : PRE_STYLE}>{value}</pre>
      <div className="actions">
        <Btn icon="copy" aria-label={t('protocols.copyValue', { name: label })}
          onClick={async () => { if (await copy(value)) notify?.showSuccess(t('common.copied')) }}>
          {!notify && isCopied() ? t('common.copied') : t('common.copy')}
        </Btn>
      </div>
    </div>
  )
}

export default CommandBlock
