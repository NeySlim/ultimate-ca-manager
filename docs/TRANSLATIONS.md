# Translations

How a translated string should read, and the terms each language uses. Which files a new
string goes into, and how to check that none is missing, are in
[CONTRIBUTING.md](../CONTRIBUTING.md); this page starts where that one ends.

These are conventions, not requirements: they describe how the interface is written today,
and a rule changes when the interface, or the maintainer's preference, does.

The built-in help is Markdown prose: the shape rules below are about interface strings, not
about a help page, while the wording and the term tables apply to both.

## Rules that hold for every language

Every example in this section has to hold for every language. A form that only one
language uses belongs on that language's page, not here.

- **Keys, placeholders and plural suffixes are not translated.** `{{count}}`, `{{name}}`,
  `%s`, `<b>…</b>` and the `_one`/`_other` suffixes travel unchanged. Placeholders may move
  inside the sentence; they may not appear, disappear or be renamed.
- **No new markup.** Interface strings carry no `*`, `#`, `>` or backticks.
- **No em dash.** Interface text avoids the long dash in every language: where English
  writes ` - `, a translation uses the sentence punctuation its own language uses for that
  role. Which punctuation that is belongs to the language page.
- **Format examples keep their ASCII separators.** A value that shows the shape of an input
  is read by a parser, not only by a reader: `,` stays `,` in a list of groups, and a
  truncated key keeps its `...`. Translating the separator breaks the input silently: the
  form accepts the value and then never splits it.
- **Protocol and product names are not translated.** ACME, SCEP, EST, OCSP, CRL, TSA, HSM,
  mTLS, S/MIME, FIPS, PEM, DER, PKCS#10, PKCS#12, API, URL, DNS, and UCM itself stay as
  they are, in every language.
- **An empty-state line is a sentence and ends with a full stop.**
- **Two settings that differ keep two different sentences.** The wording of each may change,
  but a pair of keys that name distinct things must not collapse into the same sentence.

Some of these are also enforced by tests, and CI names the key that broke. The rest (the
spacing, most of the wording) is checked in review only, so a reviewer has to know them.

## DNS provider fields

The credential labels and help texts of a DNS provider come from the server in English, and
the interface translates them with the client keys `dnsProviderFields.<type>.<field>.label`
and `.help`; a field without a key shows the server text. A provider or field added to the
registry brings its keys in `en.json` with exactly the server text, and a backend test fails
when a key is missing, different or without a field. URLs, product names and the menu paths
of a provider's console stay as written.

## Keeping a language page current

- **A language without a page still follows the rules above.** The absence of a page means
  nobody has written that language's wording down yet, not that anything goes.
- **A term is added to a language's table in the pull request that first uses it.** A new
  screen brings new words; the table is not a separate later task.
- **Reviewing a locale change means reading it against that language's page**: the rules at
  the top of this file, the term table, and the departures listed at its end.

## Language pages

| Locale | Page | Complete |
|---|---|---|
| Chinese, Simplified (`zh`) | [translations/zh.md](translations/zh.md) | yes |

A language gets its own page under `docs/translations/` when its wording is reviewed. The
page is written in the language it documents: it is for that language's translators and
reviewers, and the rules above stay in English because they are read across languages.

The page has three parts, in this order:

1. **The shape of a sentence**: one rule per line with a short example from the interface:
   spacing between scripts, punctuation, quotes, capitalisation, numbers and units, how long
   a label may be.
2. **A term table**: the English term, the wording that language uses, and the source of
   the choice; `industry` where the choice is usage rather than a rule.
3. **Notes**: what a list of rules cannot carry: two words that are easily mixed, and the
   places where the interface deliberately departs from a standard, each with its reason. A
   language may have no departures, and then the part says so.

A new page starts from this skeleton, translated:

```markdown
# <language> (<code>)

The wording rules for <the locale file> and the built-in help. The rules that apply to every
language are in [TRANSLATIONS.md](../TRANSLATIONS.md).

## The shape of a sentence

- **<rule>**: <an example from the interface>

## Term table

| English | <language> | Source |
|---|---|---|
| <term> | <wording> | <standard, vendor documentation, or industry> |

## Notes

- **<word A> and <word B>**: <what separates them>
- **<wording>**, rather than the standard's <wording>: <why>
```

A page is named after the locale file's code, verbatim: `zh.md` because the file is
`zh.json`. The name is not made more precise here: `zh-CN` names a region and `zh-Hans` a
script, and the application uses the bare `zh`, so inventing a second vocabulary for the
same locale would only make the two drift. If a locale is ever renamed, the page follows.

A variant is a locale of its own: the same table does not carry over to another script or
region. Traditional Chinese writes 憑證 and 金鑰 where Simplified writes 证书 and 密钥, and
puts its quotes as 「 」 where Simplified takes the English pair; a `zh-Hant` file would need
its own page rather than a copy of `zh`.
