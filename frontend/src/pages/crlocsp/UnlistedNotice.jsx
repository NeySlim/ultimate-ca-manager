/** The revocations the CRL served lacks: how many, why, what to do, and the list to take where the key is kept. */
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Btn } from '../../components/atelier'
import { useNotification } from '../../contexts'
import { usePermission } from '../../hooks'
import { causeOf } from '../../lib/revocationPublication'
import { downloadBlob } from '../../lib/utils'
import { casService } from '../../services'
import { UploadCRLModal } from '../cas/UploadCRLModal'
import { Notice } from '../protocols/atelierParts'
import { nameOf } from './crlRows'

export default function UnlistedNotice({ ca, reload }) {
  const { t } = useTranslation()
  const { showError } = useNotification()
  const { canWrite } = usePermission()
  const [uploading, setUploading] = useState(false)
  const { cause, todo } = causeOf(ca.signing_block || 'not_signed_yet', t)
  // Signed elsewhere: the list goes to the machine that holds the key, the CRL comes back
  const elsewhere = ['ca_offline', 'no_key', 'crl_unreadable'].includes(ca.signing_block)
  const download = async () => {
    try {
      downloadBlob(await casService.missingRevocations(ca.id), `${nameOf(ca)}-revocations.csv`)
    } catch (error) {
      showError(error.message || t('common.exportFailed'))
    }
  }
  return (
    <>
      <Notice tone="bad" id="crl-unlisted" role="note">
        {t('crlOcsp.unlisted', { count: ca.unlisted_revocations, cause })} {todo}
        {elsewhere && (
          <span className="row-actions notice-actions">
            <Btn icon="download" id="crl-missing-list" onClick={download}>{t('crlOcsp.missingList')}</Btn>
            {canWrite('crl') && <Btn icon="crl" id="crl-upload" write onClick={() => setUploading(true)}>{t('cas.uploadCrl')}</Btn>}
          </span>
        )}
      </Notice>
      {uploading && <UploadCRLModal open ca={ca} onClose={() => setUploading(false)} onSuccess={reload} />}
    </>
  )
}
