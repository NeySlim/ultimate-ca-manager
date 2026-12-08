/** A sentence naming the sub-CAs and certificates of a CA's tree, each with the plural form of the language (#490). */
export function treeCounts(t, key, subCas, certificates) {
  return t(key, {
    subCas: t('cas.deleteTree.subCas', { count: subCas }),
    certificates: t('cas.deleteTree.certificates', { count: certificates }),
  })
}
