/**
 * Revocations per day over GET /dashboard/certificate-trend: one column per UTC day, one axis, the
 * busiest day labelled, the window's total in the head and the revoked certificates a link away.
 */
import { useEffect, useRef, useState } from 'react'
import { Trans, useTranslation } from 'react-i18next'
import { Link } from 'react-router'
import { dashboardService } from '../../services'
import { usePermission } from '../../hooks/usePermission'
import { axisTop } from '../../lib/overviewHorizon'
import { OverviewCard, useCardData, useLang } from './shared'
import { EmptyLine, SeriesFrame, useWidth } from './viz'

const PERIODS = [7, 30, 90]
const DEFAULT_DAYS = 30
const H = 180
const PAD = { left: 30, right: 8, top: 18, bottom: 24 }
// Room a dated tick leaves to the right-aligned « today » label
const TODAY_ROOM = 90

function dayLabel(date, lang) {
  try { return new Intl.DateTimeFormat(lang, { day: 'numeric', month: 'short', timeZone: 'UTC' }).format(new Date(`${date}T00:00:00Z`)) } catch { return date }
}

/** The days of the answer, each with its revocations (a day the server did not count is zero). */
function revocationDays(data) {
  const trend = Array.isArray(data?.trend) ? data.trend : []
  return trend.map((d) => ({ date: d.date, revoked: Number.isFinite(d.revoked) ? d.revoked : 0 }))
}

export function RevocationsCard() {
  const { t } = useTranslation()
  const lang = useLang()
  const { hasPermission, canAny } = usePermission()
  const [days, setDays] = useState(DEFAULT_DAYS)
  const state = useCardData(() => dashboardService.getCertificateTrend(days), ['certificate'], null,
    () => dashboardService.peekCertificateTrend(days))
  const first = useRef(true)
  const { refresh } = state
  // The columns stay on screen while the other period loads
  useEffect(() => {
    if (first.current) { first.current = false; return }
    refresh()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [days])

  const series = revocationDays(state.data)
  const n = series.length
  const total = series.reduce((sum, d) => sum + d.revoked, 0)
  const max = series.reduce((m, d) => Math.max(m, d.revoked), 0)
  const peak = max > 0 ? series.findIndex((d) => d.revoked === max) : -1
  const [frame, W] = useWidth(560)
  const top = axisTop(max)
  const innerW = Math.max(1, W - PAD.left - PAD.right)
  const innerH = H - PAD.top - PAD.bottom
  const slot = innerW / Math.max(1, n)
  const bw = Math.max(2, Math.min(14, slot - 3))
  const y = (v) => PAD.top + innerH - (v / top) * innerH
  const tickEvery = n <= 7 ? 1 : 7
  const listable = canAny ? canAny('read:certificates') : hasPermission('read:certificates')

  const table = () => [{
    caption: t('overview.revocations.tableCaption', { count: n }),
    columns: [t('overview.trend.day'), t('overview.revocations.revoked')],
    rows: series.map((d) => [d.date, d.revoked]),
  }]

  return (
    <OverviewCard id="revocations" state={state} route="GET /api/v2/dashboard/certificate-trend" table={n > 0 ? table : undefined}
      help={t('overview.revocations.sub', { count: days })}
      empty={state.status === 'ready' && total === 0 && (
        <div className="panel-content"><EmptyLine text={t('overview.revocations.quiet', { count: days })} /></div>
      )}
      tools={(
        <div className="segmented" role="group" aria-label={t('overview.trend.period')}>
          {PERIODS.map((d) => (
            <button key={d} type="button" id={`revocations-${d}`} aria-pressed={days === d} onClick={() => setDays(d)}
              aria-label={t('overview.days', { count: d })}>
              {t('overview.trend.short', { count: d })}
            </button>
          ))}
        </div>
      )}>
      <div className="panel-content">
        <div className="flow-head">
          <Trans i18nKey="overview.revocations.word" count={total}
            components={[<span key="fig" className="fig" data-total={total} />, <span key="word" className="muted" />]} />
          {listable && <Link className="flow-link" to="/certificates?status=revoked">{t('overview.revocations.openList')}</Link>}
        </div>
        <div ref={frame}>
          <SeriesFrame className="flow-frame" count={n}
            label={t('overview.revocations.alt', { count: n, max, date: peak >= 0 ? dayLabel(series[peak].date, lang) : '' })}
            tipModel={(i) => ({ title: dayLabel(series[i].date, lang), rows: [{ label: t('overview.revocations.revoked'), value: series[i].revoked }] })}>
            {({ at, ref, enter }) => (
              <svg className="flow" viewBox={`0 0 ${W} ${H}`} height={H} aria-hidden="true" data-testid="revocations-chart">
                {[0, 1, 2, 3, 4].map((g) => (
                  <g key={g}>
                    <line className={g ? 'gridline' : 'axisline'} x1={PAD.left} x2={W - PAD.right} y1={y((top / 4) * g)} y2={y((top / 4) * g)} />
                    <text x={PAD.left - 8} y={y((top / 4) * g) + 4} textAnchor="end">{(top / 4) * g}</text>
                  </g>
                ))}
                {at !== null && <line className="cross" x1={PAD.left + at * slot + slot / 2} x2={PAD.left + at * slot + slot / 2} y1={PAD.top} y2={PAD.top + innerH} />}
                {series.map((d, i) => {
                  const x = PAD.left + i * slot + (slot - bw) / 2
                  return (
                    <g key={d.date} ref={ref(i)} data-day={d.date} data-revoked={d.revoked} className={at === i ? 'col static on' : 'col static'} onPointerEnter={enter(i)}>
                      <rect className="hit" x={PAD.left + i * slot} y={PAD.top} width={slot} height={innerH} />
                      {d.revoked > 0 && (
                        <rect className="bar" x={x} y={y(d.revoked)} width={bw} height={Math.max(1, y(0) - y(d.revoked))} rx="2" style={{ fill: 'var(--s1)' }} />
                      )}
                      {i === peak && <text className="lab" x={x + bw / 2} y={y(d.revoked) - 6} textAnchor="middle">{d.revoked}</text>}
                      {(i === n - 1 || ((n - 1 - i) % tickEvery === 0 && (n <= 7 || (n - 1 - i) * slot >= TODAY_ROOM))) && (
                        <text x={x + bw / 2} y={H - 6} textAnchor={i === n - 1 ? 'end' : 'middle'}>
                          {i === n - 1 ? t('overview.activity.today') : dayLabel(d.date, lang)}
                        </text>
                      )}
                    </g>
                  )
                })}
              </svg>
            )}
          </SeriesFrame>
        </div>
      </div>
    </OverviewCard>
  )
}
