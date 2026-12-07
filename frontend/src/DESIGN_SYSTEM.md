# UCM Design System

> Source of truth: `src/styles/tokens.css` (colour tokens), `src/index.css`
> (non-colour tokens, component classes),
> `src/contexts/ThemeContext.jsx` (family and mode selection) and
> the `@theme` block of `src/index.css` (Tailwind aliases). This document describes what those
> files actually implement. `src/lib/__tests__/designTokens.test.js` and
> `opacityClasses.test.js` fail the suite when the source uses a token, class or
> `var(--x)` that none of them declares.

## Theming model

Colors are **not** hardcoded. `ThemeContext.jsx` sets `data-theme` and
`data-mode` on `<html>`; `styles/tokens.css` holds one block per
`[data-theme][data-mode]` pair (bare `:root` = Atelier dark, the fallback).
`styles/tokens.system.css` repeats each block under `prefers-color-scheme` for a page
drawn by the server in System mode (no `data-mode`): after editing `tokens.css`, run
`node scripts/theme-system-fallbacks.js` (`systemModeFallbacks.test.js` fails otherwise).
There are **7 theme families** × **2 modes**; the theme menu picks the family and the mode (System, Dark, Light) apart, System resolving to dark or light in any family:

| Family | `id` | Accent (dark / light) | Rules | Character |
|--------|------|-----------------------|-------|-----------|
| Atelier (default) | `atelier` | `#86b8ff` / `#1d55bc` | `maquette.css`, `adjust.css` | flat, luminance steps |
| Aurore | `aurore` | `#a5b4ff` / `#3742bd` | `maquette.css`, `adjust.css`, `shell.css` | glow behind glass, gradients |
| Sunset | `sunset` | `#ffa15a` / `#a8410a` | `styles/families.css` | dusk sky bars, pills, warm shadows |
| Métal | `metal` | `#d2dbe4` / `#2b3640` | `styles/families.css` | monochrome steel, brushed, tight corners |
| Verre | `verre` | `#7fe6f2` / `#0a6378` | `styles/families.css` | frosted glass over drifting blobs |
| Encre | `encre` | `#aac0f6` / `#1f3a8a` | `styles/families.css` | paper and ink, IBM Plex Serif titles |
| Phosphore | `phosphore` | `#5dff8f` / `#0f6a2e` | `styles/families.css` | terminal, Fira Code, reverse video |

Every rule of a family starts with `:root[data-theme="<id>"]` and changes no markup. Its colours,
reflections and shadows are tokens of its blocks in `tokens.css`: the family's own surfaces `--x-*`
(Sunset `--x-masthead-a/b`, Métal `--x-acier-haut/bas`, Verre `--x-blob-1..3`, Phosphore
`--x-bande`), reflections `--hl`, `--sh`, `--hl-primary`, `--brush`, `--rim`, `--rim-top`,
`--rim-primary`, `--drop`, `--warm-shadow`, `--scan`, and Verre's glass opacities `--glass-a`,
`--glass-r`, `--glass-m`. The primary button's text is the family's token (`--on-accent`, `--panel`
for Encre), never the Atelier literal of `maquette.css`. Verre falls back to opaque surfaces under
`@supports not (backdrop-filter)` and `prefers-reduced-transparency: reduce` (the fallback is written
`:root[data-theme="verre"][data-mode]`, the weight of the token block, loaded after it), and blurs
nothing there. Only the top bar and the cards (`.masthead`, `.panel`) are blurred: blurring every
surface the mockup frosts halved the frame rate of a scrolled list of 200 rows with the CPU slowed
four times; the list, the status bar and the notes stay translucent without blur. Verre's fields
keep the `--control` border, like its buttons.

Fallback: a stored family that no longer exists (`gray`, `purple` or any other, in localStorage or
the server preference) reads as `atelier` in the stored mode; nothing is sent back to the server.
`sunset`, kept from 2.x, is Sunset again.

**Instance theme** (#485): the family and mode an administrator sets (`instance_theme_family`,
`instance_theme_mode`, read without a session from `GET /api/v2/instance-theme`, cached in the
browser as `ucm-instance-theme`). The family is the account's own when it chose one, else the
instance's; the mode likewise, each on its own. The browser keeps only its own choice
(`ucm-theme-family`, `ucm-theme-mode`, format `ucm-theme-v` = `2`); before format 2 the defaults
`atelier` and `system` were written unchosen, so they read as no choice.

### The 21 tokens

| Token | Role |
|-------|------|
| `--bg` `--panel` `--raised` `--hover` | Page, card, raised and hover surfaces |
| `--text` `--muted` | Primary and secondary text |
| `--line` | Decorative divider |
| `--control` | Border of controls (3:1 on `--bg`) |
| `--accent` `--selected` `--on-accent` | Accent, selected-row background, and the text colour on accent, good and bad button fills |
| `--good` `--goodbg` `--warn` `--warn-fill` `--warnbg` `--bad` `--badbg` | Status text, tinted backgrounds, and the amber fill |
| `--grad-a` `--grad-b` `--glow` | Aurore gradient and halo (accent for Atelier) |

### Chart tokens

| Token | Role |
|-------|------|
| `--s1` `--s2` `--s3` | Series (ACME, SCEP, EST and any three-series chart), one value per mode; in light mode `--s2` and `--s3` are adjusted per family to hold the floors of chartContrast |
| `--s0` | Retreat grey (`--control`): past values, the manual series, a neutral gauge |
| `--grid` | Chart grid line, solid on the card |
| `--h0` … `--h4` | One-hue heat ramp derived from the accent, palest to strongest |

`styles/__tests__/chartContrast.test.js` holds the series 3:1 on the card (the light teal at 2.8:1,
its figures always written beside it), apart from each other for every colour vision
(CIEDE2000 after simulation), and each gauge fill 3:1 on its track. The overview's widgets and the
one tooltip are in `styles/dataviz.css` and `components/overview/viz.jsx`.

`themeContrast.test.js` enforces WCAG on all 14 palettes: 4.5:1 for text pairs,
3:1 for `--accent`, `--control` and `--warn-fill` on `--bg`. All text is 4.5:1, `--on-accent`
included (on the accent, good and bad gradients, and on `--grad-a`/`--grad-b` for Aurore), as is
`--text-tertiary` on `--bg` and `--panel`. `--line` is
decorative and exempt. `themeBaseline.test.js` pins every value in
`styles/tokens.baseline.json`: change a value, update the baseline in the same
commit (`UPDATE_THEME_BASELINE=1 npx vitest run src/lib/__tests__/themeBaseline.test.js`).

### Compatibility aliases (being retired)

The pre-Atelier names (`--bg-primary`, `--text-secondary`, `--accent-danger`,
`--border`, `--icon-*`, `--gradient-*`, `--logo-gradient-*`…) are
defined once in `tokens.css` from the tokens above, so existing pages keep
rendering. New code uses the 21 tokens; an alias goes away when its last
consumer does. Icon hues, `--violet` and the logo gradient depend on the mode
only, not on the family.

**Rule.** No `#rrggbb`, `rgb()`/`rgba()`/`hsl()` literal and no Tailwind palette class
(`text-red-500`, `bg-white`, `border-gray-800`) in `src`: use a token, an alias or a helper class.
Three constants (`--ink`, `--paper`, `--scrim`) are declared in each of the 4 palettes and pinned in the baseline; `bg-scrim-NN` is the overlay. There is no `--hue-*` token.
`styles/__tests__/noHardcodedColors.test.js` enforces it and lists the exceptions with their reason.

Mode resolves from `system` / `dark` / `light` (persisted in localStorage +
server prefs). Every component must read tokens (`var(--…)` or the Tailwind
aliases below) so it adapts to all 8 combinations. Never hardcode a hex.

Documented exceptions carry fixed colors in every theme: the Ko-fi tokens
(`--kofi-coral`, `--kofi-coral-strong`, `--kofi-coral-hover`, used by
`.kofi-card` / `.kofi-badge` / `.kofi-button` / `.kofi-icon`) because they are a
third party's brand, `ProviderIcons.jsx`, the theme picker swatches, the help reader's
sepia palette, and the email preview canvas.

## Typography

### Font Sizes
| Token | Size | Usage |
|-------|------|-------|
| `text-3xs` | 12px | Micro labels, badges (12px floor, same as `text-xs`) |
| `text-2xs` | 12px | Compact table cells, small badges (12px floor) |
| `text-xs` | 12px | Secondary text, labels |
| `text-sm` | 14px | Body text, buttons |
| `text-base` | 16px | Primary content |
| `text-lg` | 18px | Section headers |
| `text-xl` | 20px | Page subtitles |
| `text-2xl` | 24px | Page titles |

`minFontSize.test.js` fails if `index.css` (its `@theme` sizes included) or `tokens.css`
declare a size below 12px, or if a component uses an arbitrary `text-[N]` class
below 12px. Inline `fontSize` styles are not covered.

### Font Families
- `font-sans` — IBM Plex Sans (UI text, line height `normal`), self-hosted (`/fonts/plex-*.woff2`)
- IBM Plex Serif — the titles of Encre only (h1, the brand, panel headings), self-hosted (`/fonts/IBMPlexSerif-*.woff2`)
- `font-mono` — Fira Code (code, serials, hashes), self-hosted. `.font-mono`
  also applies `font-size: 0.92em; letter-spacing: -0.01em` (Fira runs wide).

## Colors

All values below are the **Atelier / dark** defaults; they shift per theme family
and mode. Tailwind aliases (`@theme` in `index.css`) map to the CSS vars.

### Background
| Tailwind alias | CSS var | Usage |
|----------------|---------|-------|
| `bg-bg-primary` | `--bg-primary` | Main page background |
| `bg-bg-secondary` | `--bg-secondary` | Cards, panels |
| `bg-bg-tertiary` / `bg-bg-hover` | `--bg-tertiary` | Inputs, nested elements, hover fill |

### Text
| Tailwind alias | CSS var | Usage |
|----------------|---------|-------|
| `text-text-primary` | `--text-primary` | Headings, important text |
| `text-text-secondary` | `--text-secondary` | Body text |
| `text-text-tertiary` | `--text-tertiary` | Muted, placeholder, help text |

### Accent & status
| Tailwind alias | CSS var | Usage |
|----------------|---------|-------|
| `accent-primary` | `--accent-primary` | Primary actions, links |
| `accent-pro` | `--accent-pro` | "Pro"/highlight accent (purple/pink, theme-dependent) |
| `status-success` / `accent-success` | `--accent-success` | Valid, active |
| `status-warning` / `accent-warning` | `--accent-warning` | Expiring, pending |
| `status-danger` / `status-error` / `accent-danger` | `--accent-danger` | Expired, revoked, error |
| `status-info` | `--accent-primary` | Info, neutral |
| `border` | `--border` | Default borders |
| `border-strong` | `--border-strong` | Emphasised borders (outline button hover, floating windows) |
| `border-hover` | `--text-tertiary` | Border on hover |

`--accent-purple` exists only as a CSS var (no Tailwind alias): it backs the
`status-purple-*` tints and `Card accent="purple"`.

> **These tokens do not exist**: `accent-secondary`, `accent` (bare),
> `text-muted`, `border-primary`, `status-*-foreground`, `--status-danger`,
> `--status-error`, `--status-warning`, `--accent-info`. A class or `var()`
> naming them renders nothing, and `designTokens.test.js` fails on it. Use
> `accent-pro`, `accent-primary`, `text-tertiary`, `border` and the
> `--accent-*` vars instead.

### Opacity with CSS-var colors — use the helper classes
Tailwind's `/opacity` syntax is **not** used on these var-backed colors:
Tailwind 4 would mix `bg-bg-tertiary/40` in oklab, not in the sRGB of the
helpers, and `designTokens.test.js` rejects it. `index.css` hand-writes
`color-mix()` helpers named `<utility>-<token>-opNN` (with a `hover:`
variant where the UI needs one). The exact list is the set of `-opNN` selectors in `index.css`;
`opacityClasses.test.js` fails when the markup uses one that is not declared.
Add the missing rule rather than rounding to a neighbour.

### Status tints (theme-aware classes)
For each of `success`, `warning`, `danger` and `primary` (info):
`status-X-bg` (soft tint), `status-X-bg-solid`, `status-X-text`,
`status-X-border`. `status-purple-*` has only `bg`, `text` and `border`.
`status-badge-{success,warning,danger}` are the
gradient variants used by `badge-enhanced`.

### Icon background classes (mode-aware, set by tokens.css)
Colored tile backgrounds that avoid "ton sur ton" clashes per theme:
`icon-bg-blue`, `icon-bg-orange`, `icon-bg-amber`, `icon-bg-emerald` /
`icon-bg-green`, `icon-bg-teal` / `icon-bg-cyan`, `icon-bg-violet` /
`icon-bg-purple`, backed by `--icon-{blue,orange,amber,emerald,teal,violet}-{bg,text}`.
Derived from status tokens: `icon-bg-red` (`--accent-danger`),
`icon-bg-gray` (`--text-tertiary`).

## Spacing

| Token | Size | Usage |
|-------|------|-------|
| `gap-1` / `p-1` | 4px | Tight inline |
| `gap-2` / `p-2` | 8px | Default gap (most common) |
| `gap-3` / `p-3` | 12px | Card inner padding |
| `gap-4` / `p-4` | 16px | Section spacing |
| `px-3 py-2` | — | Button/input padding |

Vertical rhythm: `space-y-4` between sections, `space-y-2` for compact lists.

## Border Radius

| Token | Size | Usage |
|-------|------|-------|
| `rounded-sm` | 2px | Subtle |
| `rounded` / `rounded-md` | 4px | Default |
| `rounded-lg` | 6px | Cards, panels |
| `rounded-xl` | 8px | Large cards |
| `rounded-full` | 50% | Circles, pills |

Card classes (`card-soft`, `card-interactive`) use a literal `12px` radius.
Button classes (`btn-gradient`, `btn-soft`, `btn-danger-soft`,
`btn-warning-soft`) use `8px`; the `ghost` and `outline` variants keep the
`rounded-md` 4px of the base.

## Shadows & elevation

`index.css` defines a layered shadow scale (not plain Tailwind shadows):

| Var | Class | Usage |
|-----|-------|-------|
| — | `elevation-0` | No shadow |
| `--shadow-xs` | — | Resting cards (`card-soft`) and `btn-soft` |
| `--shadow-sm` | `elevation-1` | Resting buttons, hover lift |
| `--shadow-md` | `elevation-2` | Elevated cards |
| `--shadow-lg` | `elevation-3` | Dropdowns, popovers |
| `--shadow-xl` | `elevation-4` | Modals, overlays |

`elevation-glow-{primary,success,danger}` add `--shadow-glow-*` to `--shadow-md`.
Extras: `--shadow-glow-{primary,success,danger,warning}` (focus/hover glow),
`--shadow-inner-highlight`, `--shadow-inner-sm`, `--floating-window-shadow`.

## Gradients

| Var | Usage |
|-----|-------|
| `--gradient-primary` | Primary gradient buttons (`btn-gradient`) |
| `--gradient-success` / `--gradient-danger` | Success/danger gradient buttons |
| `--gradient-surface` | Panel surfaces |
| `--gradient-shine` | Highlight sheen |
| `--gradient-accent` (per theme) | Brand gradient (from `--gradient-from`/`--gradient-to`) |
| `--logo-gradient-{start,mid,end,accent}` | Logo gradient: dark `#fb923c → #f97316 → #ea580c`, light `#ea580c → #c2410c → #9a3412` |

## Glassmorphism

`--glass-blur` (12px), `--glass-bg`, `--glass-border`, `--glass-shadow` — used
for floating panels / overlays.

## Motion (timing & easing)

| Var | Value | Use |
|-----|-------|-----|
| `--duration-fast` | 150ms | Transforms, taps |
| `--duration-normal` | 250ms | Color/box-shadow |
| `--duration-slow` | 400ms | Large transitions |
| `--ease-smooth` | `cubic-bezier(0.4,0,0.2,1)` | Default |
| `--ease-out` / `--ease-bounce` / `--ease-spring` | — | Entrances, playful motion |

Keyframe animations (Tailwind): `animate-slide-up`, `animate-slide-in-right`,
`animate-pulse-slow`.

## Component Patterns

### Cards (`components/Card.jsx`)
```jsx
<Card variant="elevated" accent="primary">
  <Card.Header icon={Icon} iconColor="primary" title="Title" subtitle="…" action={…} />
  <Card.Body>Content</Card.Body>
  <Card.Footer>…</Card.Footer>
</Card>
```
- **Variants**: `default`/`soft` (`card-soft`), `elevated` (`elevation-2`),
  `bordered`. `interactive` makes it a clickable card with a lift effect
  (`card-interactive`: `translateY(-2px)` + accent-tinted border on hover).
- **`accent`** left-border: `primary`, `success`, `warning`, `danger`, `info`,
  `purple`.
- `Card.Header` renders an `IconBadge` and the title row.

### Status indicators
```jsx
<span className="w-2 h-2 rounded-full status-success-bg-solid" />
<span className="px-2 py-px rounded-full text-2xs status-success-bg status-success-text">Active</span>
```

## Application shell (`components/shell/`)

Top bar, Modules mega-menu, account popover and status bar, styled in
`components/shell/shell.css` with tokens only (no hex, no `rgba()`).

| Part | Contract |
|------|----------|
| Bar | `header` landmark, `nav` "Main navigation": Dashboard, Certificates, CAs, up to three pinned modules, then the Modules button. The active entry carries `aria-current="page"` |
| Modules menu | Disclosure, not an ARIA menu: button with `aria-expanded` + `aria-controls`, panel `nav` with one link per visible module (`groupsFor(can)`). ArrowDown opens, arrows/Home/End move, Escape closes and refocuses the button, outside click, focus leaving and a route change close it |
| Pins | Server preference `pins`, three ids at most, shown in stored order. A fourth is refused with a status message in the menu; a module whose right was withdrawn is hidden, not an error. Dashboard, Certificates and CAs are never pinned (always in the bar) |
| Account popover | Same disclosure pattern; theme family, mode and language groups use `aria-pressed` buttons |
| Status bar | Only what `/api/v2/health` reports; a missing field renders nothing |
| Phone (<= 800px) | Bar links and mega-menu give way to one native select over the same modules; touch targets are at least 44px |

Aurore (`:root[data-theme="aurore"]`) adds a drifting glow behind the page and
glass on the bars and popovers, built from `--grad-a`, `--grad-b`, `--bg` and
`--panel` with `color-mix`. `prefers-reduced-motion` stops the drift and
`prefers-reduced-transparency` replaces the glass with opaque panels.
`atelierContrast.test.js` holds the five families of #485 to their mockup's measures: own surfaces,
the primary button's text on each end of its ground, Métal's brushing stacked at worst, Phosphore's
scan lines, and Verre's glass composed over the bare ground, each blob and each pair of blobs.

## Responsive Breakpoints

| Breakpoint | Min Width |
|------------|-----------|
| (default) | 0px (mobile) |
| `sm:` | 640px |
| `md:` | 768px |
| `lg:` | 1024px |
| `xl:` | 1280px |

## Do's and Don'ts

### Do
```jsx
<p className="text-sm text-text-secondary">          // design tokens
<span className="status-danger-text">                // semantic status
<div className="p-4 space-y-4">                      // consistent spacing
<div className="bg-tertiary-op40">                   // var-color opacity helper
<div style={{ color: 'var(--accent-danger)' }}>      // a declared var when a class cannot do
```

### Don't
```jsx
<p className="text-gray-500">                         // BAD — hardcoded palette
<div style={{ color: '#ff0000' }}>                    // BAD — inline hex
<p className="text-[13px]">                            // BAD — arbitrary size
<div className="bg-bg-tertiary/40">                    // BAD — /opacity on var color
<span className="text-accent-secondary">              // BAD — token doesn't exist
<p className="text-text-muted">                       // BAD — token doesn't exist (text-text-tertiary)
<div style={{ color: 'var(--status-danger)' }}>       // BAD — var never set (--accent-danger)
```
