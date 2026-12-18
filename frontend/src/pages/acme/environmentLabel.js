// An order's environment is staging or production only for Let's Encrypt's own
// directories; any other CA is 'custom' and must not read as a test run.
export function environmentLabel(t, environment) {
  if (environment === 'production') return t('acme.production')
  if (environment === 'custom') return t('acme.environmentCustom')
  return t('acme.staging')
}
