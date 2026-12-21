/** The challenge field's error: auto-approval without a challenge (nor Intune) is refused by the server,
 * when it is new or changed; a profile saved so before is left as it is. */
export function challengeProblem(form, profile, noChallengeAllowed = false) {
  const challenge = Boolean(form.challenge_password) || Boolean(profile?.challenge_set)
  const changed = !profile || form.auto_approve !== Boolean(profile.auto_approve) || form.intune_enabled !== Boolean(profile.intune_enabled)
  return changed && form.auto_approve && !form.intune_enabled && !challenge && !noChallengeAllowed ? 'scep.autoApproveNeedsChallenge' : null
}
