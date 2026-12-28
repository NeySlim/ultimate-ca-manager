/** The client certificate of a Microsoft CA: the file is read by a route that asks for write:certificates. */
import { describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'
import '../../__tests__/pageRenderingSetup.jsx'

import { MemoryRouter } from 'react-router'
import MicrosoftCAPanel from '../panels/MicrosoftCAPanel'
import { mscaService } from '../../../services'

describe('MicrosoftCAPanel', () => {
  it.each([[['write:settings', 'admin:settings', 'read:certificates'], false], [['write:settings', 'admin:settings', 'write:certificates'], true]])(
    'with %j, offers a file: %s', async (held, offered) => {
      mscaService.getAll = vi.fn().mockResolvedValue({ data: [] })
      render(<MemoryRouter><MicrosoftCAPanel hasPermission={(p) => held.includes(p)} /></MemoryRouter>)
      fireEvent.click((await screen.findAllByRole('button', { name: /msca\.addConnection/ }))[0])
      expect(await screen.findByText('certInput.modePaste')).toBeInTheDocument()
      expect(!!screen.queryByText('certInput.modeUpload')).toBe(offered)
    })
})
