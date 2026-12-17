import { describe, it, expect, vi } from 'vitest'
import { freezeApi } from '../../e2e/support/frozen'

// The route handler freezeApi installs, given a fake route whose fetch answers *fetch*
async function handle(fetch) {
  let handler
  await freezeApi({ route: async (_pattern, fn) => { handler = fn } })
  const route = {
    request: () => ({ method: () => 'GET', url: () => 'https://ucm.test/api/v2/cas' }),
    fetch, fulfill: vi.fn(async () => {}), abort: vi.fn(async () => { throw new Error('route already handled') }),
    fallback: vi.fn(async () => {}),
  }
  return { route, done: handler(route) }
}

describe('freezeApi', () => {
  it('drops a request still in flight when the test ends, without raising', async () => {
    const { route, done } = await handle(async () => { throw new Error('route.fetch: Test ended.') })
    await expect(done).resolves.toBeUndefined()
    expect(route.abort).toHaveBeenCalled()
    expect(route.fulfill).not.toHaveBeenCalled()
  })

  it('drops a request whose page closed while its body was read', async () => {
    const response = { headers: () => ({}), status: () => 200, ok: () => true,
      body: async () => { throw new Error('response.body: Target page, context or browser has been closed') } }
    const { route, done } = await handle(async () => response)
    await expect(done).resolves.toBeUndefined()
    expect(route.fulfill).not.toHaveBeenCalled()
  })

  it('drops a request whose test ended while it was answered', async () => {
    const response = { headers: () => ({}), status: () => 200, ok: () => true, body: async () => Buffer.from('{}') }
    const { route, done } = await handle(async () => response)
    route.fulfill.mockImplementation(async () => { throw new Error('route.fulfill: Test ended.') })
    await expect(done).resolves.toBeUndefined()
  })

  it('still raises any other failure', async () => {
    const { done } = await handle(async () => { throw new Error('net::ERR_CONNECTION_REFUSED') })
    await expect(done).rejects.toThrow('ERR_CONNECTION_REFUSED')
  })
})
