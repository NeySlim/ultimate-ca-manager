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
import frLocale from '../../i18n/locales/fr.json'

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

  // Labels read in the fr-FR resources of Windows Server 2025, the GPO box of the UCM entry included
  const FRENCH_WINDOWS = [
    'Gestion de stratégie de groupe',
    'Configuration ordinateur > Stratégies > Paramètres Windows > Paramètres de sécurité > Stratégies de clé publique',
    'Client des services de certificats - Stratégie d’inscription des certificats',
    'Client des services de certificats - Inscription automatique',
    'Modèle de configuration', 'Activé', 'Intégrée Windows', 'Valider le serveur',
    'Activer pour l’inscription et le renouvellement automatiques',
    'Stratégie d’inscription à Active Directory',
    'Renouveler les certificats expirés, mettre à jour les certificats en attente et supprimer les certificats révoqués',
    'Mettre à jour les certificats qui utilisent les modèles de certificats',
    'Autorités de certification racines de confiance',
  ]

  it('fr: the guide gives the labels of a French Windows next to the English names', () => {
    const guide = fr.helpGuides.content
    const start = guide.indexOf('### Kerberos / SPNEGO')
    const section = guide.slice(start, guide.indexOf('\n### ', start + 1))
    const at = section.indexOf('Sur un Windows en français')
    expect(at).toBeGreaterThan(section.indexOf('**Ajouter une forêt**'))
    const block = section.slice(at)
    for (const label of FRENCH_WINDOWS) expect(block).toContain(label)
    for (const name of ['Group Policy Management', 'Enable for automatic enrollment and renewal', 'Validate Server']) expect(block).toContain(name)
    expect(block).not.toContain('—')
  })

  it('fr: the GPO step of the wizard points a French Windows to those labels', () => {
    expect(frLocale.xcepWstep.forestWizard.gpoWhere).toContain('Windows en français')
  })
})
