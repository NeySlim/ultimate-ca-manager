import { describe, it, expect } from 'vitest'
import { render, screen } from '@testing-library/react'
import { Textarea } from '../Textarea'

// A visible label names its field: assistive technologies and getByLabelText find it
describe('form field labels', () => {
  it('Textarea', () => {
    render(<Textarea label="PEM" />)
    expect(screen.getByLabelText('PEM').tagName).toBe('TEXTAREA')
  })
})
