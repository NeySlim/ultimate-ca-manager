/**
 * The help of the SSL Checker in its five languages (#480): no limit on the number of hosts, and
 * the wait per silent host the page multiplies, the one the server gives.
 */
import { describe, it, expect } from 'vitest'
import { helpContent } from '../helpContent'
import { helpGuides } from '../helpGuides'
import { SSL_CHECK_SECONDS, SSL_PARALLEL_CHECKS } from '../../lib/sslTargets'

const strings = (node, out = []) => {
  if (typeof node === 'string') out.push(node)
  else if (Array.isArray(node)) node.forEach((n) => strings(n, out))
  else if (node && typeof node === 'object' && Object.getPrototypeOf(node) === Object.prototype) {
    Object.entries(node).forEach(([k, v]) => { if (k !== 'icon') strings(v, out) })
  }
  return out
}
// The old limit as each language wrote it
const LIMIT = {
  en: /up to 10 hosts|at most 10\b|more than 10 hosts/,
  fr: /10 hôtes au plus|10 au plus|plus de 10 hôtes/,
  es: /10 hosts como máximo|10 como máximo|más de 10 hosts/,
  ru: /10 узлам|не более 10\b|более 10 узлов/,
  zh: /最多 10 个|超过 10 个主机/,
}
const PER_HOST = {
  en: (n) => `${n} seconds per host`, fr: (n) => `${n} secondes par hôte`, es: (n) => `${n} segundos por host`,
  ru: (n) => `${n} секунд на узел`, zh: (n) => `每个主机 ${n} 秒`,
}

// How many hosts are checked at once: the page of the tools, the estimate, the paragraph on a list (#531)
const AT_ONCE = {
  en: (n) => [`list of hosts, ${n} at a time`, `${n} hosts at a time`, `${n} are checked at the same time`],
  fr: (n) => [`liste d’hôtes, ${n} à la fois`, `${n} hôtes à la fois`, `${n} sont vérifiés en même temps`],
  es: (n) => [`lista de hosts, ${n} a la vez`, `${n} hosts a la vez`, `se verifican ${n} al mismo tiempo`],
  ru: (n) => [`списку узлов, по ${n} одновременно`, `по ${n} узла одновременно`, `проверяются по ${n} одновременно`],
  zh: (n) => [`每次同时 ${n} 个`, `同时检查 ${n} 个主机`, `按列表顺序同时检查 ${n} 个`],
}

// A list that meets the request limit waits the time the server gives, then tries the host again
const RATE_LIMIT = {
  en: /request limit[^.\n]*waits[^.\n]*tries the host again/, fr: /limite de requêtes[^.\n]*attend[^.\n]*réessaie l’hôte/,
  es: /límite de solicitudes[^.\n]*espera[^.\n]*vuelve a intentar el host/, ru: /лимит запросов[^.\n]*ждёт[^.\n]*повторяет узел/,
  zh: /请求限制[^。\n]*等待[^。\n]*重试该主机/,
}

describe('SSL Checker help', () => {
  it.each(Object.keys(RATE_LIMIT))('in %s, says a list waits out the request limit', async (lang) => {
    const text = lang === 'en'
      ? strings([helpContent.certTools, helpGuides.certTools]).join('\n')
      : strings((await import(`../help/${lang}/certTools.js`)).default).join('\n')
    expect(text).toMatch(RATE_LIMIT[lang])
  })

  it.each(Object.keys(AT_ONCE))('in %s, says how many hosts are checked at once (#531)', async (lang) => {
    const text = lang === 'en'
      ? strings([helpContent.certTools, helpGuides.certTools]).join('\n')
      : strings((await import(`../help/${lang}/certTools.js`)).default).join('\n')
    for (const words of AT_ONCE[lang](SSL_PARALLEL_CHECKS)) expect(text).toContain(words)
  })

  it.each(Object.keys(LIMIT))('in %s, describes the list saved at once and its trust store confirmation (#480)', async (lang) => {
    const text = lang === 'en'
      ? strings([helpContent.certTools, helpGuides.certTools]).join('\n')
      : strings((await import(`../help/${lang}/certTools.js`)).default).join('\n')
    expect(text).toContain('ssl-certificates.zip')
    expect(text).toContain('SHA-256')
    expect(text).toContain('write:truststore')
  })

  it.each(Object.keys(LIMIT))('in %s, sets no limit on the hosts and gives the wait per host', async (lang) => {
    const text = lang === 'en'
      ? strings([helpContent.certTools, helpGuides.certTools]).join('\n')
      : strings((await import(`../help/${lang}/certTools.js`)).default).join('\n')
    expect(text).not.toMatch(LIMIT[lang])
    expect(text).toContain(PER_HOST[lang](SSL_CHECK_SECONDS))
  })
})
