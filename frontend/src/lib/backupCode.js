// Stored codes are matched exactly: put the dashes back however the code was typed or pasted
export const BACKUP_CODE_LENGTH = 19
export const formatBackupCode = (value) => (value.toUpperCase().replace(/[^0-9A-F]/g, '').slice(0, 16).match(/.{1,4}/g) || []).join('-')
// Sixteen hex digits: no authenticator code is that long
export const isBackupCode = (value) => /^[0-9a-f]{16}$/i.test(value.replace(/[\s-]/g, ''))
