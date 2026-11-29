/**
 * The window and the network the Settings page opens in, for the tests that count its requests:
 * `showSections` sets the frames in view (IntersectionObserver), `revealSection` scrolls one in later, `recordNetwork` answers every
 * call after a delay and logs each ask and each answer in order.
 */
import { act } from '@testing-library/react'

let watched = []

export function showSections(ids) {
  const inView = (el) => ids === 'all' || ids.includes(el.id.replace(/^set-sec-/, ''))
  watched = []
  global.IntersectionObserver = class IntersectionObserver {
    constructor(callback) { this.callback = callback }
    observe(el) {
      watched.push({ el, observer: this })
      this.callback([{ target: el, isIntersecting: inView(el) }], this)
    }
    unobserve() {}
    disconnect() { watched = watched.filter((w) => w.observer !== this) }
  }
}

/** Scrolls a section's frame into view after the page opened (`showSections` left it out). */
export async function revealSection(id) {
  await act(async () => {
    for (const { el, observer } of watched.filter((w) => w.el.id === `set-sec-${id}`)) {
      observer.callback([{ target: el, isIntersecting: true }], observer)
    }
  })
}

const METHODS = ['get', 'post', 'put', 'patch', 'delete', 'request', 'upload']

export function recordNetwork(apiClient, { delay = 20 } = {}) {
  const log = []
  for (const method of METHODS) {
    apiClient[method].mockReset()
    apiClient[method].mockImplementation((url) => {
      log.push({ kind: 'ask', url })
      return new Promise((resolve) => setTimeout(() => {
        log.push({ kind: 'answer', url })
        resolve({ data: [] })
      }, delay))
    })
  }
  const asked = () => log.filter((e) => e.kind === 'ask').map((e) => e.url)
  const askIndex = (url) => log.findIndex((e) => e.kind === 'ask' && e.url === url)
  const answerIndex = (url) => log.findIndex((e) => e.kind === 'answer' && e.url === url)
  // Quiet: every ask answered and nothing new asked over a few idle periods (rendering in jsdom is slow)
  const quiet = async ({ step = 150, calm = 3, max = 60 } = {}) => {
    let still = 0
    let seen = -1
    for (let i = 0; i < max && still < calm; i += 1) {
      await act(() => new Promise((resolve) => setTimeout(resolve, step)))
      const answered = log.filter((e) => e.kind === 'answer').length
      still = log.length === seen && answered * 2 === log.length ? still + 1 : 0
      seen = log.length
    }
  }
  return { log, asked, askIndex, answerIndex, quiet }
}

