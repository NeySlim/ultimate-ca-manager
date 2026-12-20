/** An empty block offers one action, or several in their order (the first one primary when asked), each one possibly disabled. */
import { describe, it, expect } from 'vitest'
import { render, screen } from '@testing-library/react'
import { EmptyBlock } from '../EmptyBlock'

describe('EmptyBlock actions', () => {
  it('draws a single action as before', () => {
    render(<EmptyBlock id="x" title="None" action={{ label: 'Add', icon: 'plus', primary: true }} />)
    expect(screen.getByRole('button', { name: 'Add' })).toHaveClass('btn', 'primary')
  })

  it('draws several actions in their order, each with its own state', () => {
    render(<EmptyBlock id="x" title="None" action={[
      { label: 'Add a forest', icon: 'plus', primary: true, disabled: true },
      { label: 'Add a profile', icon: 'plus' },
    ]} />)
    const [first, second] = screen.getAllByRole('button')
    expect(first).toHaveTextContent('Add a forest')
    expect(first).toHaveClass('primary')
    expect(first).toBeDisabled()
    expect(second).toHaveTextContent('Add a profile')
    expect(second).not.toHaveClass('primary')
    expect(second).toBeEnabled()
  })
})
