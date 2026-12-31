/** A text of several lines is a real list: numbered steps without their written number, other lines as bullets. */
import { describe, it, expect, afterEach } from 'vitest'
import { render, screen, cleanup } from '@testing-library/react'
import { TextLines } from '../TextLines'

afterEach(cleanup)
const items = () => screen.getAllByRole('listitem').map((li) => li.textContent)

describe('TextLines', () => {
  it('draws numbered lines as an ordered list and keeps the sentence before them', () => {
    render(<TextLines text={'Free, five minutes:\n\n1. Sign in.\n2. Copy the ID.'} />)
    expect(screen.getByRole('list').tagName).toBe('OL')
    expect(items()).toEqual(['Sign in.', 'Copy the ID.'])
    expect(screen.getByText('Free, five minutes:').closest('li')).toBeNull()
  })

  it('draws the other lines as bullets, blank ones left out', () => {
    render(<TextLines text={'One.\n\nTwo.'} className="small" />)
    expect(screen.getByRole('list').tagName).toBe('UL')
    expect(screen.getByRole('list')).toHaveClass('text-lines', 'small')
    expect(items()).toEqual(['One.', 'Two.'])
  })
})
