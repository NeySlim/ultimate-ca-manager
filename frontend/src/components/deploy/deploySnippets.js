/**
 * Text the deployment assistant gives to copy onto the server.
 */
// The OpenSSH public form (type, base64, optional comment): nothing in it can close the quotes below
const PUBLIC_KEY_SHAPE = /^[A-Za-z0-9-]+ [A-Za-z0-9+/=]+( [A-Za-z0-9@._-]+)?$/

/** The command run as the target's account that appends `publicKey` to its authorized_keys, or null for a key out of shape. */
export function authorizeKeyCommand(publicKey) {
  if (typeof publicKey !== 'string' || !PUBLIC_KEY_SHAPE.test(publicKey)) return null
  return `mkdir -p ~/.ssh && chmod 700 ~/.ssh && printf '%s\\n' '${publicKey}' >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys`
}
