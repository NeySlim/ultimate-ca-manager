# Release texts

A file named `<version>.md` here (for example `3.2.md`) is used as the body of that version's GitHub release notes, in place of the list taken from the CHANGELOG, followed by links to the full CHANGELOG and to the upgrade notes. The release candidates of a version show the same text (`3.2-rc1` reads `3.2.md`).

From 3.2, every stable release has one: the release workflow refuses to publish a stable without it. It is a short summary for users, grouped by theme, written when the first release candidate is cut. 2.254.N releases keep the CHANGELOG list.
