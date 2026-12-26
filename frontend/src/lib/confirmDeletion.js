/**
 * The one confirmation of a deletion: its title names the object, its text says what goes with it and
 * when the server refuses. type: a key of confirmDelete.effect. Resolves true when confirmed.
 */
export function askDeletion(showConfirm, t, type, name) {
  return showConfirm(t(`confirmDelete.effect.${type}`), {
    title: t('confirmDelete.title', { name }), confirmText: t('common.delete'), variant: 'danger',
  })
}
