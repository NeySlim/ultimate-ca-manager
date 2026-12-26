/** The column beside the issue form: what the template, the authority and the policies impose. */
import { Icon } from '../../../components/atelier/Icon'
import { Facts } from '../../../components/atelier/Detail'
import { keyLabel } from '../../../lib/certificateDetail'
import { P, SAN_LABEL, SAN_TYPES, num } from './issueForm'
import { withName } from './withName'

export function IssueHint({ id, t, template, signers, caLabel, unlisted, singleLabels, pqPairOnly, defaultDays, enforcedSanTypes, templateSanTypes, canUseCsr, allowedDigests, defaultEkus, ekuLabel }) {
  const digest = template?.digest ? String(template.digest).toUpperCase().replace(/^SHA(\d)/, 'SHA-$1') : null
  const sanTypes = enforcedSanTypes || (templateSanTypes.length ? templateSanTypes : SAN_TYPES)
  return (
    <aside className="field-hint" aria-labelledby={id('hint-title')} data-testid="issue-hint">
      <h3 id={id('hint-title')}><Icon name="shield" /> {t(`${P}hintTitle`)}</h3>
      <p>{template ? withName(t, `${P}hintTemplate`, template.name) : t(`${P}hintNoTemplate`)}</p>
      <Facts items={[
        {
          label: t(`${P}hintAuthorities`),
          value: signers.length <= 3 ? signers.map(caLabel).join(', ') || t(`${P}noneFem`) : t(`${P}hintCaCount`, { count: signers.length }),
          sub: unlisted > 0 && <span data-testid="unlisted-cas">{t(`${P}hintExcluded`, { count: unlisted })}</span>,
        },
        {
          label: t(`${P}hintAlgorithms`),
          value: <span data-testid="hint-algorithms">{singleLabels.length ? singleLabels.map((l) => keyLabel(l, t)).join(', ') : t(`${P}hintAlgorithmsNone`)}</span>,
          sub: pqPairOnly && t(`${P}hintPqPairOnly`),
        },
        [t(`${P}hintValidity`), t(`${P}hintValidityValueEnd`, { days: num(defaultDays) })],
        [t(`${P}hintSans`), <>{sanTypes.map((s) => SAN_LABEL[s]).join(', ')}
          {!enforcedSanTypes && templateSanTypes.length > 0 && <span className="muted"> {t(`${P}hintSansSuggested`)}</span>}</>],
        canUseCsr && [t(`${P}hintCsr`), t(`${P}hintCsrAccepted`)],
        {
          label: t(`${P}hintHashEku`),
          value: `${digest || t(`${P}hintHashCa`)} · ${defaultEkus.length ? defaultEkus.map(ekuLabel).join(', ') : t(`${P}ekusNone`)}`,
          sub: allowedDigests && t(`${P}hintDigestsAllowed`, { list: allowedDigests.map((x) => x.toUpperCase().replace(/^SHA(\d)/, 'SHA-$1')).join(', ') }),
        },
      ]} />
      <p>{t(`${P}hintFooter`)}</p>
    </aside>
  )
}
