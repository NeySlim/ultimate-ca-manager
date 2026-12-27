import type { Page } from '@playwright/test'

/**
 * Of the events the server announces, this page hears those `mine` accepts, none by default: on the shared instance the
 * messages of the tests beside take the one message line. To call before the page is opened.
 */
export async function hearOnly(page: Page, mine: (event: string) => boolean = () => false) {
  await page.routeWebSocket(/socket\.io/, (ws) => {
    const server = ws.connectToServer()
    ws.onMessage((m) => server.send(m))
    server.onMessage((m) => { if (!String(m).startsWith('42["event"') || mine(String(m))) ws.send(m) })
  })
}
