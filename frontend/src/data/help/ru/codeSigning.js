export default {
  helpContent: {
    title: 'Code Signing',
    subtitle: 'Sign programs from a CI',
    overview: 'A CI signs Windows programs (EXE, DLL, MSI) with a certificate of UCM. It sends the digest of the file only, and the private key stays in UCM.',
    sections: [
      {
        title: 'Profiles',
        items: [
          { label: 'Profile', text: 'One certificate, what may be signed with it, and the API keys it accepts' },
          { label: 'New key', text: 'The API key of a CI, shown once with the commands to paste. It signs with this profile and does nothing else' },
          { label: 'Disable', text: 'Takes effect at once: no key of the profile signs any more' },
          { label: 'Delete', text: 'Revokes its keys. The private key of its certificate can be exported again if no other profile uses it' },
        ]
      },
      {
        title: 'Signatures',
        items: [
          { label: 'Search', text: 'By the digest of the file first, then by profile, key, certificate, state and date' },
          { label: 'File', text: 'The name the CI declared: UCM never sees the file, so it does not verify it' },
          { label: 'Maybe signed', text: 'A signature may have been made, and UCM did not return it: it is not counted as signed' },
        ]
      },
    ],
    tips: [
      'Renew the certificate in place: the profile follows it',
      'Give each CI its own key, limited to its addresses',
    ],
    warnings: [
      'If a key leaks: revoke it, search what it signed, and revoke the certificate if a file should not have been signed',
    ],
    related: ['Certificates', 'TSA', 'My Account']
  },
  helpGuides: {
    title: 'Code Signing',
    content: `
## Overview

A CI signs Windows programs (EXE, DLL, MSI) with a certificate of UCM. The file stays on the CI and the private key stays in UCM.

## Setting Up

1. Issue a **code signing** certificate, RSA 3072 or ECDSA P-256. UCM must hold its key
2. In **Timestamping**, set a dedicated RSA or ECDSA certificate and enable the service
3. In **Code Signing**, create a profile with the certificate
4. Open the profile, then **New key**. Store the key among the secrets of the CI: it is shown once
5. Paste in the CI the commands shown with the key

The CI needs \`osslsigncode\` 2.17 and \`jq\`.

## Profiles

- **Who signs**: only an API key created from the profile. A session does not sign, an administrator's included
- **Reserved key**: as long as a profile names the certificate, no export, recovery or deployment gives its private key out
- **Cannot sign**: the panel of the profile says why, an expired certificate for instance
- **Options**: the types of files, the digests, the timestamp and the number of signatures per hour
- **Timestamp**: without one, a signature is no longer valid once the certificate expires

## Signatures

Every signature is recorded before UCM returns it. The journal is never purged.

- Search first by the digest the CI sent: \`osslsigncode verify\` shows it, it is not the one of the whole file
- The name of the file is the one the CI declared, **not verified**
- **Maybe signed**: a signature may have been made and was not returned. It is never counted as signed

## If a Key Leaks

1. Revoke the key, or **Disable** the profile: both take effect at once
2. In **Signatures**, filter on the key and the dates
3. If a file should not have been signed, revoke the certificate: the dialog says how many files it signed, and since when
`
  }
}
