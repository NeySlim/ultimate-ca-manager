// The form codes are issued in; applied when sending, never while typing (the cursor would jump)
export const formatBackupCode = (value) => (value.toUpperCase().replace(/[^0-9A-F]/g, '').slice(0, 16).match(/.{1,4}/g) || []).join('-')
// Sixteen hex digits, whatever dash a word processor put between them: no authenticator code is that long
export const isBackupCode = (value) => /^[0-9a-f]{16}$/i.test(value.replace(/[\s\u2010-\u2015\u2212-]/g, ''))
