/** `base`, or `base (2)`, `base (3)`… the first one `taken` does not hold, case and surrounding spaces aside. */
export function uniqueLabel(base, taken) {
  const used = new Set(taken.map((l) => String(l).trim().toLowerCase()))
  if (!used.has(base.trim().toLowerCase())) return base
  for (let n = 2; ; n++) {
    const candidate = `${base} (${n})`
    if (!used.has(candidate.toLowerCase())) return candidate
  }
}
