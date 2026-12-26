/** A message that sends to a page names it as its menu entry does, in every language: the name it bore before is nowhere to be found. */
import { describe, expect, it } from 'vitest'
import { moduleById } from '../../navigation/registry'

const LOCALES = import.meta.glob('../locales/*.json', { eager: true, import: 'default' })
const languages = Object.entries(LOCALES).map(([path, texts]) => [path.match(/(\w+)\.json$/)[1], texts])
const at = (texts, key) => key.split('.').reduce((o, k) => o?.[k], texts)

const SENDS_TO = {
  hsm: ['cas.create.hsmNoProviderConfigured', 'cas.create.hsmAskAdmin', 'sshCas.modal.hsmKeyHelper'],
  cas: ['certificates.prefillFile.isCa', 'tools.importAsCa', 'tools.importAsCaWithRequestKey', 'scep.wizard.rootCertRootHidden', 'scep.wizard.caHidden', 'scep.wizard.seeCasPage'],
  tsa: ['cas.cabf.fix.tsa', 'settings.fipsPreflight.checks.tsa_signer_unapproved_key.remedy'],
  'ssh-cas': ['sshHosts.token.noHostCa'],
  'acme-client': ['connectionTest.reasons.loopback_blocked'],
}
// SSH and HSM are words of the messages too: there the page is told by its quotes, or by its link
const named = (id, label) => new RegExp(['hsm', 'ssh-cas'].includes(id) ? `(<link>|[“„«「]\\s?)${label}(\\s?[“”»」]|</link>)` : label)

describe('the pages named in the messages', () => {
  it.each(languages)('%s', (_lang, texts) => {
    for (const [id, keys] of Object.entries(SENDS_TO)) {
      const label = at(texts, moduleById(id).labelKey)
      const former = at(texts, moduleById(id).formerKey || moduleById(id).labelKey)
      for (const key of keys) {
        expect(at(texts, key), key).toMatch(named(id, label))
        if (former !== label) expect(at(texts, key), key).not.toContain(former)
      }
    }
  })
})
