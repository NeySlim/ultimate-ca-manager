/**
 * The server's rules for an archive's password (services/backup): 12 characters at least, 8 of them
 * distinct, 6 for 16 characters or more (#346). Characters are counted as the server does, not as UTF-16 units.
 */
export const BACKUP_PASSWORD_MIN = 12

export function backupPasswordProblem(password, t) {
  const characters = password ? [...password] : []
  if (characters.length < BACKUP_PASSWORD_MIN) return t('settings.passwordMinLength')
  const distinct = new Set(characters).size
  const required = characters.length >= 16 ? 6 : 8
  return distinct < required ? t('settings.backupPasswordTooRepetitive', { distinct, required }) : null
}
