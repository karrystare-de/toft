// What a key does by where the focus is, on every page of the console: Del takes the page's own thing
// from the page's head alone.
import { afterEach, expect, it, vi } from 'vitest'
import type * as Keys from '../src/keys'
import { focusedNow, keysNow } from '../src/keys'
import { onTop } from '../src/modal'
import { addresses } from './addresses'
import { saysOf } from './buttons'
import { later, open, settled, type ShownPage } from './page'
import { FURTHER, leave, type State } from './states'
import { instead, live, parts } from './watched'

vi.mock('../src/keys', async (original) => (await import('./watched')).watching(await original<typeof Keys>()))
afterEach(() => { instead.of = null; live.clear(); parts.clear(); leave() })

const STATES: State[] = [...addresses.map((one) => ({ ...one, name: one.address, go: () => undefined })), ...FURTHER]
async function there({ address, answers, typed, go }: State): Promise<ShownPage> {
  const page = await open(address, typeof answers === 'function' ? answers() : answers, typed)
  await vi.dynamicImportSettled()
  await settled()
  await go(page)
  await later(500)
  instead.of = []
  return page
}
/** What a press of it would do, where the focus is. */
function pressing(init: KeyboardEventInit): { acts: string[]; taken: boolean } {
  instead.of = []
  const event = new KeyboardEvent('keydown', { bubbles: true, cancelable: true, composed: true, ...init })
  ;(focusedNow() ?? document.body).dispatchEvent(event)
  return { acts: instead.of, taken: event.defaultPrevented }
}
const FOCUSABLE = 'a[href], button, input, select, textarea, [tabindex]'
const nameOf = (one: Element) => (one.matches('button') ? saysOf(one) : one.getAttribute('aria-label') ?? (one.textContent ?? '').replace(/\s+/g, ' ').trim()).slice(0, 60)

/** What each page's Del may be pressed from, besides the page itself: the title and the buttons of the
 * one thing that it takes. Nothing else on the page, and no other link, ever stands here. */
const HEADS: Record<string, string[]> = {
  'screens/artifacts/ArtifactPage.vue': ['Add link', 'Archive', 'Copy link', 'Supersede…'],
  'screens/artifacts/SavedViews.vue': ['Delete it', 'Unpin x', 'xpinned'], // of the view that is open, and no other
  'screens/documents/MoreMenu.vue': ['Archive', 'Copy link', 'More', 'Move to trash', 'Rename…', 'Save version', 'Start a project from this design'],
  'screens/initiatives/InitiativePage.vue': ['Archive', 'Copy link', 'Edit…'],
  'screens/lakes/ContractTab.vue': ['Check now', 'Clear it', 'Set other rules…'],
  'screens/library/FileMenu.vue': ['Archive', 'Copy ![[…]]', 'Copy the link to this page', 'Download', 'More', 'Move to the trash', 'Rename', 'its title'],
  'screens/runtimes/RuntimePage.vue': ['Doctor', 'Install…', 'Remove…', 'Reset…', 'Test a plugin…', 'Uninstall…'],
  'screens/storage/ScopePage.vue': ['Copy in…', 'Mark…', 'New folder…', 'Trash scope…'],
  'screens/tenants/TenantPage.vue': ['Archive'],
  'screens/vault/ProfilePage.vue': ['Archive', 'Edit', 'its title'],
}
const DEL = { key: 'Delete', code: 'Delete' }
const took = new Map(Object.keys(HEADS).map((file) => [file, new Set<string>()]))
it.each(STATES)('$name: Del is the page’s only where the page’s own thing has the focus', { timeout: 30_000 }, async (state) => {
  const page = await there(state)
  const its = [...live].find(({ act, can }) => act === 'remove' && can())
  if (!its || onTop.value) return
  const wrong: string[] = []
  const press = () => {
    const works = pressing(DEL).acts.length > 0
    const [said, waits] = [keysNow().some(({ lines }) => lines.some(({ keys }) => keys === 'Delete')), keysNow().some(({ later: how }) => how?.includes('Del, '))]
    if (said !== works || waits === works) wrong.push(`the sheet says it ${said ? 'works' : waits ? 'waits' : 'is not there'}`)
    return works
  }
  ;(document.activeElement as HTMLElement | null)?.blur()
  expect(press(), 'while nothing has the focus').toBe(true)
  const through = () => {
    const button = its.button?.() ?? null
    for (const one of page.all(FOCUSABLE)) {
      one.focus()
      if (document.activeElement !== one || !press() || one !== button && one.contains(button)) continue
      const name = one.matches('h1') ? 'its title' : nameOf(one)
      took.get(its.file)?.add(name)
      if (!one.matches('button, h1') || !HEADS[its.file]?.includes(name)) wrong.push(`${one.tagName} “${name}” takes the page’s thing`)
    }
  }
  through()
  const more = page.all('button[aria-expanded=false]').find((one) => saysOf(one) === 'More')
  if (more) {
    instead.of = null
    await page.click(more)
    through()
  }
  expect([...new Set(wrong)]).toEqual([])
})
it('and works from all of that', () => {
  expect(Object.fromEntries([...took].map(([file, names]) => [file, [...names].sort()]))).toEqual(HEADS)
})
