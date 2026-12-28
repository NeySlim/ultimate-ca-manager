// Deletions whose decided approval requests stay, or that an approval policy refuses: one sentence more
const APPROVALS = ['user', 'certificate', 'group']

/**
 * The one confirmation of a deletion: its title names the object, its text says what goes with it and
 * when the server refuses. type: a key of confirmDelete.effect; more: a sentence added. Resolves true when confirmed.
 */
export function askDeletion(showConfirm, t, type, name, more = '') {
  const said = [t(`confirmDelete.effect.${type}`), APPROVALS.includes(type) && t(`confirmDelete.approvals.${type}`), more]
  return showConfirm(said.filter(Boolean).join(' '), {
    title: t('confirmDelete.title', { name }), confirmText: t('common.delete'), variant: 'danger',
  })
}
