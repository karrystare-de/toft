// Whether each moment that a page shows is in the one form (`when`), with the whole of it on hover.
const MONTH = '(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)'
/** What a moment looks like, in the form and in none. After its weekday it is a time that was planned
 * (`Thu 24 Dec 09:15 to 14:30`), and a file may have one in its name. */
const FORM = new RegExp(`(?:today|yesterday|tomorrow|(?<!(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun) )(?<!\\d)\\d{1,2} ${MONTH}) \\d\\d:\\d\\d`, 'i')
const WHOLE = /\d{4}-\d\d-\d\d \d\d:\d\d:\d\d/
const SECONDS = /(?<![\d:])\d\d:\d\d:\d\d(?![\d:])/
const AGO = /\b\d+ (?:s|min|h|days?|months?|years?) ago\b|\bjust now\b|\bin \d+m\b/
const BY_HAND = /\b\d{4}-\d\d-\d\d(?! \d\d\.\d\d)/
const NUMBERS = /\b\d{1,2}([/.])\d{1,2}\1\d{4}\b/
/** An hour without its day, but for one of a span: `09:00–10:00`, `09:15 to 14:30`. */
const BARE = /(?<![\d:.–-]|\d\d:\d\d to )\b(?:[01]\d|2[0-3]):[0-5]\d\b(?![\d:.–-]| to \d)/
/** Where the hours are those of a plan, under the day that they are of: Today's schedule, the week of all
 * levels, and all of the page Schedule. */
const PLANNED = '[data-rows=schedule], [aria-labelledby=every-schedule]'
const LEFT = /[\uE000\uE001]/ // `timed`, where nothing draws it
/** Texts of the reader's own, of a run or of a database, and what is typed or may be: no moment of the
 * page's. What is only read out has no hover. */
const NOT_OURS = 'pre, code, .mono, .log, textarea, kbd, [role=grid], .hidden[aria-live], [id$=-help], .cm-editor, .snippet, .command'

/** Each moment that is written otherwise; `exact` on a run's page, which has the seconds. */
export function oddTimes(root: ParentNode & Node, exact = false): string[] {
  const odd: string[] = []
  const isPlan = root.querySelector('main h1')?.textContent === 'Schedule'
  const walk = document.createTreeWalker(root, NodeFilter.SHOW_TEXT)
  for (let node = walk.nextNode(); node; node = walk.nextNode()) {
    const [text, holds] = [node.nodeValue ?? '', node.parentElement]
    if (LEFT.test(text)) odd.push(`“${text.trim()}” is not drawn`)
    if (!holds || holds.closest(NOT_OURS)) continue
    const wrong = [
      [AGO, 'is no moment'], [BY_HAND, 'is written by hand'], [NUMBERS, 'is written by hand'], ...(exact ? [] : [[SECONDS, 'has seconds']]),
    ] as [RegExp, string][]
    for (const [looks, why] of wrong) if (looks.test(text)) odd.push(`“${text.trim()}” ${why}`)
    const isWhole = WHOLE.test(holds.closest('[title]')?.getAttribute('title') ?? '')
    if (!isWhole && !isPlan && !holds.closest(PLANNED) && BARE.test(text.replace(new RegExp(FORM, 'gi'), ''))) odd.push(`“${text.trim()}” has no day`)
    if (FORM.test(text) && !isWhole) odd.push(`“${text.trim()}” has no whole moment on hover`)
  }
  // what has no text of its own to rest the mouse on: a hover, a name
  for (const one of (root as ParentNode).querySelectorAll('[title], [aria-label]'))
    for (const said of [one.getAttribute('title') ?? '', one.getAttribute('aria-label') ?? ''])
      for (const [looks, why] of [[AGO, 'is no moment'], [LEFT, 'is not drawn']] as const) if (looks.test(said)) odd.push(`“${said}” ${why}`)
  return odd
}
