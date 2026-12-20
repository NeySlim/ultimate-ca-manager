/**
 * The forest wizard in the five help languages: an item of the Windows enrollment section and a
 * paragraph of the settings guide; neither copies the commands, whose one source is the wizard.
 */
import { describe, it, expect } from 'vitest'
import { helpContent } from '../helpContent'
import { helpGuides } from '../helpGuides'
import es from '../help/es/settings'
import fr from '../help/fr/settings'
import ru from '../help/ru/settings'
import zh from '../help/zh/settings'

const LANGS = [
  ['en', helpContent.settings, helpGuides.settings.content],
  ['es', es.helpContent, es.helpGuides.content],
  ['fr', fr.helpContent, fr.helpGuides.content],
  ['ru', ru.helpContent, ru.helpGuides.content],
  ['zh', zh.helpContent, zh.helpGuides.content],
]
const windowsItems = (content) => content.sections.find((s) => (s.items || []).some((i) => /Kerberos/.test(i.label) && /Docker/.test(i.label))).items
const COMMANDS = ['New-ADUser', 'setspn -S', 'ktpass /out', 'addent ', 'klist get', 'Get-Certificate']

describe('the forest wizard in the help', () => {
  it.each(LANGS)('%s: an item of the Windows section names the steps and the permissions', (lang, content) => {
    const item = windowsItems(content).at(-1)
    for (const word of ['ktpass', 'ktutil', 'write:xcep', 'read:kerberos', 'write:kerberos']) expect(item.text, lang).toContain(word)
    for (const command of COMMANDS) expect(item.text, lang).not.toContain(command)
  })

  it.each(LANGS)('%s: the guide says the commands are composed, without copying them', (lang, content, guide) => {
    const start = guide.indexOf('### Kerberos / SPNEGO')
    const section = guide.slice(start, guide.indexOf('\n### ', start + 1))
    // The paragraph under Kerberos / SPNEGO opens with the item's name
    expect(section, lang).toContain(`**${windowsItems(content).at(-1).label}**`)
    expect(section, lang).toContain('`HTTP/<')
    for (const command of COMMANDS) expect(section, lang).not.toContain(command)
  })
})
