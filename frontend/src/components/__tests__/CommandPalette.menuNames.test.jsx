/**
 * The palette lists each page under the name the side menu gives it, its group there as the
 * hint (« Vue d'ensemble · Navigation », « Modèles · Certificats »), and
 * typing that name finds the page, in each of the ten languages.
 */
import { fireEvent, render, screen } from '@testing-library/react'
import { readFileSync, readdirSync } from 'node:fs'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const lang = vi.hoisted(() => ({ tree: {} }))
const lookup = (tree, key) => key.split('.').reduce((o, k) => (o == null ? o : o[k]), tree)

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key) => lookup(lang.tree, key) ?? key, i18n: { language: 'en' } }),
}))
vi.mock('react-router', () => ({ useNavigate: () => vi.fn() }))
vi.mock('../../hooks/useOpenEntity', () => ({ useOpenEntity: () => vi.fn() }))
vi.mock('../../hooks', () => ({
  useAllRecentHistory: () => ({ allRecent: [], refreshHistory: vi.fn() }),
  useAllFavorites: () => ({ allFavorites: [], refreshFavorites: vi.fn() }),
}))
vi.mock('../../services', () => ({ searchService: { globalSearch: vi.fn().mockResolvedValue({}) } }))

import { CommandPalette } from '../CommandPalette'
import { menuOf } from '../../navigation/registry'

const localesDir = join(dirname(fileURLToPath(import.meta.url)), '../../i18n/locales')
const locales = Object.fromEntries(readdirSync(localesDir).filter((f) => f.endsWith('.json'))
  .map((f) => [f.replace('.json', ''), JSON.parse(readFileSync(join(localesDir, f), 'utf8'))]))

// Every entry of the side menu: [its name there, its group there]
const menuPages = () => {
  const { top, groups, foot } = menuOf({ isAdmin: () => true, hasPermission: () => true })
  return [
    ...[...top, ...foot].map((e) => [e.labelKey, 'commands.categories.navigation']),
    ...groups.flatMap((g) => g.entries.map((e) => [e.labelKey, g.labelKey])),
  ]
}
const results = () => [...document.querySelectorAll('.command-result')]
  .map((b) => `${b.querySelector('.name').textContent} · ${b.querySelector('.hint')?.textContent}`)

describe('the palette under the names of the menu', () => {
  beforeEach(() => { lang.tree = locales.fr })

  it('names the pages as the menu does (fr)', () => {
    render(<CommandPalette open onOpenChange={vi.fn()} />)
    expect(results()).toEqual(expect.arrayContaining([
      'Vue d’ensemble · Navigation', 'Approbations · Navigation', 'Outils · Navigation', 'Certificats · Certificats', 'Autorités · Certificats',
      'Modèles · Certificats', 'Serveur ACME · Enrôlement', 'CRL et OCSP · Certificats', 'SSH · SSH', 'Activité · Gouvernance', 'HSM · Administration',
    ]))
  })

  it.each(Object.keys(locales))('%s: each name of the menu finds its page, its group as the hint', (code) => {
    lang.tree = locales[code]
    expect(Object.keys(locales)).toHaveLength(10)
    render(<CommandPalette open onOpenChange={vi.fn()} />)
    const field = screen.getByRole('searchbox')
    for (const [labelKey, groupKey] of menuPages()) {
      const name = lookup(lang.tree, labelKey)
      const group = lookup(lang.tree, groupKey)
      expect(typeof name, `${code}: ${labelKey}`).toBe('string')
      fireEvent.change(field, { target: { value: name } })
      expect(results(), `${code}: ${name}`).toContain(`${name} · ${group}`)
    }
  })
})
