// A round dot says how a run went, or that it goes on, and nothing else has one. What else had one says
// it by a word, or by a sign of its own shape; and no colour alone says anything.
import { readdirSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { createApp, h } from 'vue'
import LevelDot from '../src/components/LevelDot.vue'
import SavedSign from '../src/components/SavedSign.vue'
import StatusDot from '../src/components/StatusDot.vue'
import editorLook from '../src/editor/look.ts?raw'
import { STATUSES } from '../src/status'

const route = vi.hoisted(() => ({ params: { level: 'acme' } }))
vi.mock('vue-router', () => ({ useRoute: () => route }))

const SRC = join(import.meta.dirname, '..', 'src')
const css = readFileSync(join(SRC, 'style.css'), 'utf-8').replaceAll('\r\n', '\n').replace(/\/\*[\s\S]*?\*\//g, '')
const pages = readdirSync(SRC, { recursive: true, encoding: 'utf-8' }).filter((name) => name.endsWith('.vue')).map((name) => name.replaceAll('\\', '/'))

afterEach(() => { document.body.replaceChildren(); route.params.level = 'acme' })
function shown(what: Parameters<typeof h>[0], given: object): HTMLElement {
  const place = document.body.appendChild(document.createElement('p'))
  createApp({ render: () => h(what as never, given) }).mount(place)
  return place
}
/** What stands there for the eye: without the words that are only read out. */
function seen(place: Element): string {
  const eye = place.cloneNode(true) as Element
  for (const one of eye.querySelectorAll('.hidden')) one.remove()
  return eye.textContent?.replace(/\s+/g, ' ').trim() ?? ''
}
const read = (place: Element) => place.textContent?.replace(/\s+/g, ' ').trim()

describe('a round dot', () => {
  it('is drawn by one component, so it stands for a run wherever it is', () => {
    const drawn = pages.filter((name) => /<[^>]*class="[^"]*(?<![\w-])(?:dot|level-dot)(?![\w-])[^"]*"/.test(readFileSync(join(SRC, name), 'utf-8')))
    expect(drawn).toEqual(['components/StatusDot.vue'])
  })
  it('is the only round thing of the sheet', () => {
    const round = [...css.matchAll(/([^{}]+)\{([^{}]*)\}/g)].filter(([, , body = '']) => /border-radius: 50%/.test(body)).map(([, selector = '']) => selector.trim())
    expect(round).toEqual(['.dot'])
  })
  it('has a name for each way a run goes, which is read where no words stand beside it', () => {
    for (const status of STATUSES) {
      const alone = shown(StatusDot, { status })
      expect([alone.querySelector('.dot')?.getAttribute('title'), read(alone)]).toEqual([read(alone), expect.stringMatching(/\w/)])
      const said = shown(StatusDot, { status, said: true })
      expect([read(said), said.querySelector('.dot')?.getAttribute('aria-hidden')]).toEqual(['', 'true'])
    }
  })
  it('has a colour of its own for each, but for what was stopped and what is not known', () => {
    const bare = STATUSES.filter((status) => !new RegExp(`\\.dot:is\\([^)]*\\.ran-${status}\\b`).test(css))
    expect(bare).toEqual(['cancelled'])
  })
  it('has the same colours in a text, whose card of a preset draws one of its own: no style of the page is in there', () => {
    const ground = (sheet: string, dot: string, status: string) => {
      const rules = [...sheet.matchAll(new RegExp(`\\.${dot}(?::is\\(([^)]*)\\))?'?:? \\{[^}]*?background(?:Color)?: '?(var\\(--[\\w-]+\\))`, 'g'))]
      return (rules.find(([, of]) => of?.split(', ').includes(`.ran-${status}`)) ?? rules.find(([, of]) => of === undefined))?.[2]
    }
    expect(STATUSES.map((status) => [status, ground(editorLook, 'cm-dot', status)])).toEqual(STATUSES.map((status) => [status, ground(css, 'dot', status)]))
    expect(ground(css, 'dot', 'partial')).toBe('var(--warn)')
  })
})

describe('whose a row is', () => {
  it('Personal’s, in a tenant: its sign, a lock and its name, for the eye too', () => {
    const row = shown(LevelDot, { personal: true })
    expect(seen(row)).toBe('Personal')
    expect(read(row)).toBe('Personal read-only here')
    expect([row.querySelectorAll('.lock .icon').length, row.querySelector('.level-square')?.classList.contains('tone-personal')]).toEqual([1, true])
  })
  it('has its name once where the words beside it say it', () => {
    const row = shown(LevelDot, { personal: true, said: true })
    expect([seen(row), row.querySelectorAll('.lock .icon').length]).toEqual(['', 1])
  })
  it('the level’s own have the sign alone, in Personal as well: nothing there is another’s', () => {
    expect(seen(shown(LevelDot, { personal: false })) + (document.querySelector('.lock') ? 'a lock' : '')).toBe('')
    route.params.level = 'personal'
    const own = shown(LevelDot, { personal: true })
    expect([seen(own), own.querySelector('.lock'), own.querySelector('.level-square')?.classList.contains('tone-personal')]).toEqual(['', null, true])
  })
})

it('whether what was typed is kept has a sign of its own shape for each, not a colour', () => {
  const drawn = (['good', 'busy', 'bad'] as const).map((look) => shown(SavedSign, { look }).querySelector('.icon path')?.getAttribute('d'))
  expect(new Set(drawn).size).toBe(3)
  expect(drawn.every(Boolean)).toBe(true)
})
