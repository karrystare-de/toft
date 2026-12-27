// A preset that a document's text shows, `![[preset:NAME]]` alone on its line: a card with what it
// calls, its last run and Run. Run is a link to the preset's page, where its form is, filled in:
// nothing starts from a text, whoever wrote it.
import type { Drawn } from '../../editor/embeds'
import { labelOf, pageIn } from '../../levels'
import { statusLabel } from '../../status'
import { visible } from '../../text'
import { when, wholeMoment } from '../../time'
import { openIn, openNamed } from '../artifacts/address'
import { bareOf, briefly, type Card, type Shown } from '../library/shapes'
import { line, link, moment, type Open, part } from './parts'

const NAMED = /^!\[\[\s*(?:personal:\s*)?preset:\s*(.*?)\s*\]\]$/ // a link that says itself what it names

/** How `shown` looks when it is a preset, or a link that says so has nothing to show; nothing for any
 * other. */
export function presetDrawn(level: string, written: string, shown: Shown | null, open: Open): Partial<Drawn> {
  if (!shown) {
    const name = NAMED.exec(written)?.[1]
    return name === undefined ? {} : { make: () => line(`No preset is called ${briefly(visible(name))} here. `, link(pageIn(level, 'presets'), open, '', 'See the presets there are')) }
  }
  if (shown.is !== 'preset') return {}
  const { id, title, status, preset } = shown
  const name = briefly(visible(title))
  const to = openIn(level, { id, type: 'preset', name: title, status })
  const page = (words: string) => link(to, open, '', words)
  if (status !== 'active') return { make: () => line(`The preset ${name} is ${visible(status)}, so nothing runs it here. `, page('Open it')) }
  if (!preset) return { make: () => line(`The preset ${name} could not be read. `, page('Open it')) }
  if (level !== 'personal' && id.startsWith('personal:')) return { make: () => theirs(level, title, preset.own, page, open) }
  if (!preset.operation) return { make: () => line(`The preset ${name} has no call to make: its save did not finish. `, page('Open it')) }
  if (!preset.runs) return { make: () => line(`The preset ${name} can’t run now. `, page('Its page says why')) }
  return {
    same: JSON.stringify([shown, when(preset.last_run_at)]), // today's run is yesterday's one day on
    make: () => card(level, title, preset, page, open),
    between: () => line(`${name} is a preset: alone on a line it shows as a card with Run. `, page('Open it')),
  }
}

type Page = (words: string) => HTMLElement
/** One of personal's, in a tenant: its page takes the copy that runs. */
function theirs(level: string, title: string, own: boolean, page: Page, open: Open): HTMLElement {
  const at = visible(labelOf(level))
  const what = `${briefly(visible(title))} is Personal’s preset, and ${at} runs only its own`
  return own
    ? line(`${what}, which it has under that name. `, link(openNamed(level, 'preset', bareOf(title)), open, '', `Open ${at}’s`))
    : line(`${what}: take a copy first. `, page('Use here…'))
}
function card(level: string, title: string, preset: Card, page: Page, open: Open): HTMLElement {
  const run = page(`Run in ${visible(labelOf(level))}…`)
  run.className = 'cm-shows-run'
  run.title = 'Opens its form, filled in: nothing runs before you press Run there'
  const element = part('span', part('b', visible(bareOf(title))), part('code', visible(preset.operation ?? '')), lastRun(level, preset, open), run)
  element.className = 'cm-shows-card of-preset'
  return element
}
function lastRun(level: string, { last_status, last_run_at, last_run }: Card, open: Open): HTMLElement {
  if (!last_run || !last_status) {
    const none = part('span', 'not run here yet')
    none.className = 'cm-shows-ran'
    return none
  }
  const dot = part('span')
  dot.className = `cm-dot ran-${last_status.replace(/[^a-z_]/g, '')}`
  const ran = link(pageIn(level, 'runs', last_run), open, 'cm-shows-ran', dot, part('span', `${visible(statusLabel(last_status))} `, last_run_at ? moment(last_run_at) : ''))
  ran.title = `Its last run here: ${wholeMoment(last_run_at)}`
  return ran
}
