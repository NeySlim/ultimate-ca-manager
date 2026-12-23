/** #499: the tags offered and the tag filter, on the effective tag the server gives each CA. */
import { describe, it, expect } from 'vitest'
import { matchesTag, sameTag, tagsOf } from '../caTags'
import { buildForest, filterCAs } from '../../pages/cas/caTree'
import { ca } from '../../pages/cas/__tests__/caFixtures'

const LIST = [
  ca(1, { name: 'Root', tag: 'Prod', effective_tag: 'Prod' }),
  ca(2, { name: 'Mid', type: 'intermediate', parent_id: 1, effective_tag: 'Prod', tag_inherited: true }),
  ca(3, { name: 'Lab', type: 'intermediate', parent_id: 1, tag: 'Bench, Paris', effective_tag: 'Bench, Paris' }),
  ca(4, { name: 'Bare', effective_tag: null }),
  ca(5, { name: 'Shout', effective_tag: 'PROD' }),
]
const names = (list) => list.map((x) => x.name)

describe('the tags of the CAs listed', () => {
  it('offers each once whatever its case, sorted, none for a list without a tag', () => {
    expect(tagsOf(LIST)).toEqual(['Bench, Paris', 'Prod'])
    expect(tagsOf([LIST[3], {}])).toEqual([])
    expect(tagsOf(null)).toEqual([])
  })

  it('keeps the CAs of a tag, inherited ones included, or those without', () => {
    expect(names(filterCAs(LIST, { tag: 'prod' }))).toEqual(['Root', 'Mid', 'Shout'])
    expect(names(filterCAs(LIST, { tag: '' }))).toEqual(['Bare'])
    expect(names(filterCAs(LIST, { tag: 'nobody' }))).toEqual([])
    expect(names(filterCAs(LIST, { tag: 'Prod', view: 'intermediates' }))).toEqual(['Mid'])
    expect(filterCAs(LIST, {})).toHaveLength(5)
    expect(matchesTag(LIST[0], null)).toBe(true)
  })

  it('reads the inner spaces of a typed address as one, as the server does', () => {
    expect(names(filterCAs(LIST, { tag: ' bench,  paris ' }))).toEqual(['Lab'])
    expect(sameTag('Site \t Paris', 'site paris')).toBe(true)
    expect(sameTag('Site Paris', 'SiteParis')).toBe(false)
  })

  it('keeps in the tree the branch that leads to a match', () => {
    const forest = buildForest(LIST, { tag: 'Bench, Paris' })
    expect(names(forest.roots)).toEqual(['Root'])
    expect(names(forest.kids.get(1))).toEqual(['Lab'])
  })
})
