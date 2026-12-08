/**
 * AC1: a subject label of the Create CA dialog wears its DN token exactly once,
 * in English, Japanese, Russian and Chinese alike (no "OU (OU)" repeats).
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen } from '@testing-library/react'

const i18nMock = vi.hoisted(() => ({ locales: {}, current: 'en' }))

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key) => key.split('.').reduce((node, part) => (node == null ? node : node[part]), i18nMock.locales[i18nMock.current]) ?? key,
  }),
}))

vi.mock('../../../services', () => ({
  casService: { create: vi.fn() },
  hsmService: { getProviders: vi.fn(() => Promise.resolve({ data: [] })), getSigningKeys: vi.fn() },
}))

vi.mock('../../../contexts', () => ({
  useNotification: () => ({ showSuccess: vi.fn(), showError: vi.fn() }),
}))

vi.mock('../../../hooks', () => ({
  useWebSocket: () => ({ muteToasts: vi.fn() }),
}))

vi.mock('../../../lib/utils', () => ({
  extractData: (r) => r?.data ?? r,
  cn: (...a) => a.filter(Boolean).join(' '),
  downloadBlob: vi.fn(),
}))

import en from '../../../i18n/locales/en.json'
import ja from '../../../i18n/locales/ja.json'
import ru from '../../../i18n/locales/ru.json'
import zh from '../../../i18n/locales/zh.json'
import { CreateCAModal } from '../CreateCAModal'

i18nMock.locales = { en, ja, ru, zh }

const DOUBLE_TOKEN = /[（(]\s*(CN|C|ST|L|O|OU)\s*[)）]\s*[（(]\s*(CN|C|ST|L|O|OU)\s*[)）]/

const EXPECTED = {
  en: ['Common name (CN)', 'Country (C)', 'State or province (ST)', 'Locality (L)', 'Organization (O)', 'Organizational unit (OU)'],
  ja: ['コモンネーム (CN)', '国 (C)', '都道府県 (ST)', '市区町村 (L)', '組織 (O)', '組織単位 (OU)'],
  ru: ['Общее имя (CN)', 'Страна (C)', 'Регион (ST)', 'Город (L)', 'Организация (O)', 'Подразделение (OU)'],
  zh: ['通用名称 (CN)', '国家 (C)', '省/州 (ST)', '地区 (L)', '组织 (O)', '组织单位 (OU)'],
}

describe('CreateCAModal DN labels', () => {
  beforeEach(() => vi.clearAllMocks())

  for (const code of ['en', 'ja', 'ru', 'zh']) {
    it(`${code}: each subject label wears its token exactly once`, () => {
      i18nMock.current = code
      const { container } = render(<CreateCAModal open onClose={vi.fn()} cas={[]} onSuccess={vi.fn()} />)
      for (const label of EXPECTED[code]) expect(screen.getByLabelText(label)).toBeInTheDocument()
      expect(container.textContent).not.toMatch(DOUBLE_TOKEN)
    })
  }
})
