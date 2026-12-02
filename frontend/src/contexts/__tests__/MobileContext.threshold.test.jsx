/** The whole interface switches to its phone layout at 800 px, as the Atelier mockup and the CSS do. */
import { describe, it, expect, afterEach } from 'vitest'
import { render, screen } from '@testing-library/react'
import { MobileProvider, useMobile } from '../MobileContext'

function Probe() {
  const { isMobile, isDesktop } = useMobile()
  return <output>{`${isMobile}/${isDesktop}`}</output>
}

const at = (width) => {
  window.innerWidth = width
  return render(<MobileProvider><Probe /></MobileProvider>)
}

const mock = window.matchMedia
afterEach(() => { window.innerWidth = 1024; window.matchMedia = mock })

describe('MobileContext threshold', () => {
  it.each([[800, 'true/false'], [801, 'false/true'], [880, 'false/true'], [390, 'true/false']])('at %i px reads %s', (width, expected) => {
    at(width)
    expect(screen.getByRole('status')).toHaveTextContent(expected)
  })
  // A zoomed window 800.5 px wide: innerWidth reads it rounded down, the stylesheets' query reads it wide
  it('follows the stylesheets between 800 and 801 px, where innerWidth rounds the width down', () => {
    window.matchMedia = (query) => ({ matches: query === 'not all and (max-width: 800px)', media: query, addEventListener() {}, removeEventListener() {} })
    at(800)
    expect(screen.getByRole('status')).toHaveTextContent('false/true')
  })
})
