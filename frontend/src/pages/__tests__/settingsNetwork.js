/** The network a page opens in, for the tests that count its requests: every call answered after a delay, each ask logged. */
import { act } from '@testing-library/react'

const METHODS = ['get', 'post', 'put', 'patch', 'delete', 'request', 'upload']

export function recordNetwork(apiClient, { delay = 20 } = {}) {
  const asked = []
  let answered = 0
  for (const method of METHODS) {
    apiClient[method].mockReset()
    apiClient[method].mockImplementation((url) => {
      asked.push(url)
      return new Promise((resolve) => setTimeout(() => {
        answered += 1
        resolve({ data: [] })
      }, delay))
    })
  }
  // Quiet: every ask answered and nothing new asked over a few idle periods (rendering in jsdom is slow)
  const quiet = async ({ step = 150, calm = 3, max = 60 } = {}) => {
    let still = 0
    let seen = -1
    for (let i = 0; i < max && still < calm; i += 1) {
      await act(() => new Promise((resolve) => setTimeout(resolve, step)))
      still = asked.length && asked.length === seen && answered === asked.length ? still + 1 : 0
      seen = asked.length
    }
  }
  return { asked, quiet }
}
