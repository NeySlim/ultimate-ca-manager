import '@testing-library/jest-dom'
import { vi, afterEach } from 'vitest'
import { dropAllDrafts } from '../lib/draftMemory'
import { dropSharedRequests } from '../lib/sharedRequest'

// Drafts kept for the tab live in module memory: none passes from one test to the next
afterEach(() => { dropAllDrafts(); dropSharedRequests() })

// Mock window.matchMedia
Object.defineProperty(window, 'matchMedia', {
  writable: true,
  value: vi.fn().mockImplementation(query => ({
    matches: false,
    media: query,
    onchange: null,
    addListener: vi.fn(),
    removeListener: vi.fn(),
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
    dispatchEvent: vi.fn(),
  })),
})

// Mock ResizeObserver. A class, not an arrow returning an object: the real one is
// called with `new`, and a mock that cannot be constructed fails only in the
// components that observe something.
global.ResizeObserver = class ResizeObserver {
  constructor(callback) { this.callback = callback }
  observe() {}
  unobserve() {}
  disconnect() {}
}

// IntersectionObserver: every element observed is in view, as on a window tall enough for the
// whole page (the Settings sections load when shown); a test narrows the view with its own
global.IntersectionObserver = class IntersectionObserver {
  constructor(callback) { this.callback = callback }
  observe(target) { this.callback([{ target, isIntersecting: true, intersectionRatio: 1 }], this) }
  unobserve() {}
  disconnect() {}
}
