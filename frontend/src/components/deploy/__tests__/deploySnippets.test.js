/**
 * The command that authorises UCM's deploy key on the server: composed only around a key of the
 * OpenSSH public form, so nothing the key carries can leave the quotes it is written in.
 */
import { describe, expect, it } from 'vitest'
import { authorizeKeyCommand } from '../deploySnippets'

const ED = 'ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIHk3xQ9n0bq0m5r6Yb0a4l7v2o1u8p/9z+Q= ucm-deploy'
const EC = 'ecdsa-sha2-nistp256 AAAAE2VjZHNhLXNoYTItbmlzdHAyNTYAAAAIbmlzdHAyNTY='

describe('5 authorizeKeyCommand', () => {
  it('5 writes the command around the key, to the byte', () => {
    expect(authorizeKeyCommand(ED)).toBe(
      `mkdir -p ~/.ssh && chmod 700 ~/.ssh && printf '%s\\n' '${ED}' >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys`)
    expect(authorizeKeyCommand(EC)).toBe(
      `mkdir -p ~/.ssh && chmod 700 ~/.ssh && printf '%s\\n' '${EC}' >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys`)
  })

  it('5 gives no command for a key out of shape', () => {
    for (const bad of [
      `${ED}' ; rm -rf ~ '`, `ssh-ed25519 AAAA'b= ucm`, `ssh-ed25519 AAAA= ucm-deploy\nssh-rsa BBBB= other`,
      `ssh-ed25519 AAAA= ucm;deploy`, `ssh-ed25519 AAAA=;id`, `${ED}\n`, '', null, undefined, 'ssh-ed25519',
      `ssh-ed25519  AAAA= two-spaces`, `ssh-ed25519 AAAA= $(id)`,
    ]) expect(authorizeKeyCommand(bad), JSON.stringify(bad)).toBeNull()
  })
})
