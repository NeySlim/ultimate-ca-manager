/**
 * The words of a search are marked without React asking for keys: the children of an element
 * keep the form JSX gave them. A file of its own, as React warns once per component and file.
 */
import { afterEach, describe, expect, it, vi } from 'vitest'
import { render } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { GuideContent } from '../GuideContent'
import { QuickHelp } from '../QuickHelp'

const draw = (node) => render(<MemoryRouter>{node}</MemoryRouter>).container

afterEach(() => vi.restoreAllMocks())

describe('marking the words of a search', () => {
  it('asks no key of a chapter\'s table or of a quick help\'s heading', () => {
    const errors = vi.spyOn(console, 'error').mockImplementation(() => {})
    const md = ['## Root CA', '| Kind | Note |', '|---|---|', '| Root | offline |'].join('\n')
    const chapter = draw(<GuideContent chapter="cas" markdown={md} highlight={['root']} />)
    const quick = { title: 'Nav', overview: 'The top bar', sections: [{ title: 'Bar', items: ['Top item', { label: 'Pin', text: 'keeps a top page' }] }] }
    const help = draw(<QuickHelp content={quick} highlight={['top']} />)
    expect(chapter.querySelector('table td mark')).toHaveTextContent('Root')
    expect(help.querySelectorAll('mark.guide-hit')).toHaveLength(3)
    expect(errors.mock.calls.filter(([m]) => String(m).includes('unique "key"'))).toEqual([])
  })
})
