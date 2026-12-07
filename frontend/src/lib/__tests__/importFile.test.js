/** A file is DER when its bytes are one SEQUENCE that fills it, else read as text without its byte order mark. */
import { describe, expect, it } from 'vitest'
import { decodeText, looksLikeDer } from '../importFile'

const bytes = (...b) => new Uint8Array(b)

describe('looksLikeDer', () => {
  it('takes a SEQUENCE whose length, short or long, fills the file', () => {
    expect(looksLikeDer(bytes(0x30, 0x01, 0x05))).toBe(true)
    expect(looksLikeDer(new Uint8Array([0x30, 0x81, 0x80, ...new Array(0x80).fill(0)]))).toBe(true)
    expect(looksLikeDer(bytes(0x30, 0x80, 0x05, 0x00, 0x00))).toBe(true)  // BER, indefinite length
  })

  it('refuses another tag, a length that does not fill the file and text', () => {
    expect(looksLikeDer(bytes(0x31, 0x01, 0x05))).toBe(false)
    expect(looksLikeDer(bytes(0x30, 0x02, 0x05))).toBe(false)
    expect(looksLikeDer(bytes(0x30, 0x01, 0x05, 0x0a))).toBe(false)
    expect(looksLikeDer(bytes(0x30, 0x85, 0, 0, 0, 0, 1, 0))).toBe(false)
    expect(looksLikeDer(new TextEncoder().encode('0 is not a SEQUENCE'))).toBe(false)
  })
})

describe('decodeText', () => {
  it('drops the byte order mark of UTF-8 and UTF-16', () => {
    expect(decodeText(bytes(0xef, 0xbb, 0xbf, 0x41))).toBe('A')
    expect(decodeText(bytes(0xff, 0xfe, 0x41, 0x00))).toBe('A')
    expect(decodeText(bytes(0xfe, 0xff, 0x00, 0x41))).toBe('A')
  })
})
