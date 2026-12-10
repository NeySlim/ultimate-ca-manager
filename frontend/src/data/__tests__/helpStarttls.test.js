/**
 * The SSL Checker and discovery help describe the STARTTLS protocol choice (#496) in each help
 * language, with the ports `auto` reads as STARTTLS ones.
 */
import { describe, it, expect } from 'vitest'
import { helpContent } from '../helpContent'
import { helpGuides } from '../helpGuides'
import esTools from '../help/es/certTools'
import frTools from '../help/fr/certTools'
import ruTools from '../help/ru/certTools'
import zhTools from '../help/zh/certTools'
import esDisc from '../help/es/discovery'
import frDisc from '../help/fr/discovery'
import ruDisc from '../help/ru/discovery'
import zhDisc from '../help/zh/discovery'

const PORTS = /\b25\b.*?\b587\b.*?\b143\b.*?\b110\b.*?\b389\b.*?\b21\b/s
const text = (content) => JSON.stringify(content)

describe.each([
  ['en', helpContent.certTools, helpGuides.certTools.content, helpContent.discovery, helpGuides.discovery.content],
  ['es', esTools.helpContent, esTools.helpGuides.content, esDisc.helpContent, esDisc.helpGuides.content],
  ['fr', frTools.helpContent, frTools.helpGuides.content, frDisc.helpContent, frDisc.helpGuides.content],
  ['ru', ruTools.helpContent, ruTools.helpGuides.content, ruDisc.helpContent, ruDisc.helpGuides.content],
  ['zh', zhTools.helpContent, zhTools.helpGuides.content, zhDisc.helpContent, zhDisc.helpGuides.content],
])('%s help', (_lang, tools, toolsGuide, discovery, discoveryGuide) => {
  it('names STARTTLS and the ports auto reads, in the panel and the guide of both pages', () => {
    for (const content of [text(tools), toolsGuide, text(discovery), discoveryGuide]) {
      expect(content).toContain('STARTTLS')
      expect(content).toMatch(PORTS)
    }
  })
})
