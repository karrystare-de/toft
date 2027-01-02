// The sheet of keys (F1, and ? where nothing is typed): what it says is what works where the focus
// is, in the buttons' own words, and it goes away and gives the focus back.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ACTS, HARMS } from '../src/acts'
import { keysNow, pageActs, shownKeys } from '../src/keys'
import { onTop } from '../src/modal'
import { addresses } from './addresses'
import { saysOf } from './buttons'
import { later, open, settled, type ShownPage } from './page'
import { FURTHER, into, leave, PARTS, type State } from './states'

afterEach(leave)
const SHEET = '.key-sheet'
const RUNS = '/l/acme/runs'
/** What the sheet says, by group: each line, `what it does: its keys`, and what is said under them. */
function said(page: ShownPage): Record<string, string[]> {
  return Object.fromEntries(page.all(`${SHEET} .key-group`).map((group) => [group.getAttribute('aria-label') ?? '', [
    ...[...group.querySelectorAll('li')].map((line) => {
      const [does, combos] = line.children
      return `${does?.textContent}: ${[...combos?.children ?? []].map((one) => (one.matches('.keys') ? [...one.querySelectorAll('kbd')].map((key) => key.textContent).join('+') : one.textContent)).join(' ')}`
    }),
    ...[...group.querySelectorAll('p')].map((line) => line.textContent ?? ''),
  ]]))
}
async function shown(state: string): Promise<ShownPage> {
  const place = addresses.find(({ path, address }) => path === state || address === state)
  const found = place ? { ...place, name: state, go: () => undefined } : FURTHER.find(({ name }) => name === state)
  if (!found) throw new Error(`no state is called “${state}”`)
  return there(found)
}
async function there({ address, answers, typed, go }: State): Promise<ShownPage> {
  const page = await open(address, typeof answers === 'function' ? answers() : answers, typed)
  await vi.dynamicImportSettled()
  await settled()
  await go(page)
  await later(500) // a question takes no key at first
  return page
}
/** Type a ?, whose key is at `code` on this keyboard: whether the page took it. */
const question = (code: string, on: Element = document.body) => {
  const event = new KeyboardEvent('keydown', { key: '?', code, shiftKey: true, bubbles: true, cancelable: true, composed: true })
  on.dispatchEvent(event)
  return settled().then(() => event.defaultPrevented)
}

describe('it opens', () => {
  it('on F1, and on ? by what is typed and not by its place, and the focus goes back as it closes', async () => {
    const page = await open(RUNS)
    const button = page.all('main button')[0] as HTMLElement
    button.focus()
    await page.press('F1')
    expect(document.activeElement?.matches(SHEET)).toBe(true) // so the arrows scroll it, and it is read out
    await page.press('F1')
    expect(page.all(SHEET)).toEqual([])
    expect(document.activeElement).toBe(button)
    expect(await question('Minus')).toBe(true) // a German keyboard has it there
    expect(page.all(SHEET)).toHaveLength(1)
    expect(await question('Slash', page.the(SHEET, ''))).toBe(true)
    expect(page.all(SHEET)).toEqual([])
    expect(document.activeElement).toBe(button)
  })
  it.each([['Esc', (page: ShownPage) => page.press('Escape')], ['a click outside', (page: ShownPage) => page.click(page.the(SHEET, ''))], ['its button', (page: ShownPage) => page.click(page.the(`${SHEET} button`, 'Close'))]])('and closes on %s', async (_, close) => {
    const page = await open(RUNS)
    await page.press('F1')
    await page.click(page.the(`${SHEET} h2`, '')) // one in it is no click outside
    expect(page.all(SHEET)).toHaveLength(1)
    await close(page)
    expect(page.all(SHEET)).toEqual([])
    expect(onTop.value).toBeUndefined()
  })
  it('once while the key is held, and takes it from the browser each time, which opens its help on it', async () => {
    const page = await open(RUNS)
    for (const repeat of [false, true, true, true]) {
      const event = new KeyboardEvent('keydown', { key: 'F1', code: 'F1', repeat, bubbles: true, cancelable: true })
      document.body.dispatchEvent(event)
      await settled()
      expect(event.defaultPrevented).toBe(true)
      expect(page.all(SHEET)).toHaveLength(1)
    }
  })
  it('on F1 in a field too, where ? is a letter, and says which keys wait until one is out of it', async () => {
    const page = await shown('library/:id')
    await page.press('F2')
    const field = document.activeElement as Element
    expect(field.matches('input')).toBe(true)
    expect(await question('Slash', field)).toBe(false)
    expect(page.all(SHEET)).toEqual([])
    await page.press('F1')
    expect(page.all(SHEET)).toHaveLength(1)
    expect(Object.values(said(page)).flat().join('\n')).not.toMatch(/: Del$/m)
    await page.press('F1')
    expect(document.activeElement).toBe(field)
  })
})

describe('it says', () => {
  it('the page’s keys in the words of its buttons, then those of every page', async () => {
    const page = await open(RUNS)
    await page.press('F1')
    const groups = said(page)
    expect(Object.keys(groups)).toEqual(['This page', 'In the menu', 'On every page'])
    expect(groups['This page']).toContain('To the filter: Alt+Q')
    expect(groups['On every page']).toEqual(expect.arrayContaining(['Change the level: Alt+1 to 3', 'These keys: F1 or ?', 'Search and commands: Ctrl+K']))
    expect(page.the(SHEET, '').textContent).toContain('Runs and jobs. What stands here works now.')
  })
  it('of a key that no button shows what it does now, and nothing once that is done', async () => {
    const page = await shown('tasks')
    const does = (keys: string) => keysNow().flatMap(({ lines }) => lines).find((line) => line.keys === keys)?.does
    expect(does('Alt+B')).toBe('Show the list')
    await page.press('Alt+B')
    expect(does('Alt+B')).toBe('Show the board')
    expect(does('Alt+Q')).toBe('To the filter')
    await page.press('Alt+Q')
    expect(does('Alt+Q')).toBeUndefined()
  })
  it('under a form over the page its own keys alone, with what works whatever is open', async () => {
    const page = await shown('a new query that is typed')
    const name = onTop.value?.getAttribute('aria-label') ?? ''
    await page.press('F1', document.body)
    const groups = said(page)
    expect(page.the(SHEET, '').textContent).toContain(`${name}. What stands here works now.`)
    expect(groups).toEqual({ [name]: ['Close, and keep what I typed: Esc', 'Discard it: Alt+L'], 'In the SQL': ['Tab goes into the SQL. F1 there shows its keys.'], 'On every page': ['Capture: Ctrl+Shift+Space', 'These keys: F1'] }) // a ? is typed in there
  })
  it('and under a question its yes and its no', async () => {
    const page = await shown('vault/:profile')
    await page.press('Delete')
    await later(500)
    await page.press('F1')
    expect(said(page)).toEqual({ 'Archive partner?': ['Archive it: Alt+Y', 'Keep it: Esc'], 'On every page': ['Capture: Ctrl+Shift+Space', 'These keys: F1 or ?'] })
    await page.press('F1')
    await page.press('Delete') // the key that asked is no yes
    expect(page.the('[role=alertdialog]', 'Archive partner?')).toBeTruthy()
    expect(page.asked.filter(({ method, path }) => method === 'POST' && !path.endsWith('/visit'))).toEqual([])
  })
  it('with what is open in the page before the page, and only the keys that it leaves to it', async () => {
    const page = await shown('projects/:name')
    await page.press('Alt+U')
    await page.press('F1')
    const groups = said(page)
    expect(groups['What is open here']).toEqual(expect.arrayContaining(['Remove a package…: R', 'Run a uv command…: V']))
    expect(groups['This page']).toEqual(expect.arrayContaining(['Close the menu: Esc', 'Run extract: Alt+R']))
    await page.press('F1')
    await page.press('Escape')
    await page.press('F1')
    expect(JSON.stringify(said(page))).not.toMatch(/uv command|Close the menu/)
  })
  it.each(PARTS)('%s the keys that it takes itself, before any other (%s)', async (name, state, box) => {
    const page = await shown(state)
    let at = into(page, box)
    if (at?.matches('.cm-content')) await page.press('Ctrl+End', at) // no line goes above the first
    expect(at, 'the focus').not.toBe(document.body)
    const group = keysNow().find((one) => one.name === name)
    expect(group?.lines.length, name).toBeGreaterThan(0)
    const missed: string[] = []
    // what goes elsewhere comes last; Enter and Tab are the browser's own on a link and in a text, and a sign is typed
    const all = (group?.lines ?? []).flatMap(({ keys }) => keys.split(' | ')).filter((one) => !['Tab', 'Shift+Tab', '>', '/'].includes(one) && !(one === 'Enter' && at?.matches('a, button')))
    const last = (one: string) => (/^Ctrl\+Enter$/.test(one) ? 2 : /^(Escape|Enter)$/.test(one) ? 1 : 0)
    for (const one of all.sort((a, b) => last(a) - last(b))) {
      if (at && !at.isConnected) { // what the last one opened elsewhere closed it here
        leave()
        at = into(await shown(state), box)
      }
      const parts = one.split(/(?<=.)\+/)
      const key = parts.pop() ?? ''
      const event = new KeyboardEvent('keydown', {
        key: key === 'Space' ? ' ' : parts.includes('Shift') || key.length > 1 ? key : key.toLowerCase(), code: /^[A-Z]$/.test(key) ? `Key${key}` : key, keyCode: key.length === 1 ? key.charCodeAt(0) : 0,
        altKey: parts.includes('Alt'), ctrlKey: parts.includes('Ctrl'), shiftKey: parts.includes('Shift'), bubbles: true, cancelable: true, composed: true,
      })
      at?.dispatchEvent(event)
      await settled()
      if (!event.defaultPrevented) missed.push(one)
    }
    expect(missed).toEqual([])
  })
  it('those of the side with the focus, and calls the sheet after that page', async () => {
    const page = await shown('a page beside another')
    const beside = page.the('.beside-page', '')
    await page.press('F1')
    const left = [page.the(SHEET, '').textContent, said(page)]
    await page.press('F1')
    ;(beside.querySelector('button, a') as HTMLElement).focus()
    await page.press('F1')
    const right = [page.the(SHEET, '').textContent, said(page)]
    expect(left[0]).toContain('Runs and jobs')
    expect(right[0]).toContain('Open sessions')
    expect(right[1]).not.toEqual(left[1])
  })
  it.each(addresses)('no way to a thing that is not there, on a page with nothing in it: $address', async ({ address }) => {
    const page = await there({ name: address, address, answers: {}, go: () => undefined })
    const ways = keysNow().filter(({ name }) => name !== 'On every page').flatMap(({ lines }) => lines).filter(({ does }) => /^(To|Into) /.test(does))
    const nowhere: string[] = []
    for (const { does, keys } of ways) {
      ;(document.activeElement as HTMLElement | null)?.blur()
      await page.press(keys)
      if (document.activeElement === document.body) nowhere.push(does)
    }
    expect(nowhere).toEqual([])
  })

  it.each([...addresses.map((one) => ({ ...one, name: one.address, go: () => undefined })), ...FURTHER])('the key of each button that can be pressed, and of none that can’t, and Ctrl+K has the same: $name', async (state) => {
    const page = await there(state)
    const shows = (one: Element | null): boolean => !one || (one as HTMLElement).style.display !== 'none' && shows(one.parentElement)
    const buttons = page.all<HTMLButtonElement>('button').filter((one) => (!onTop.value || onTop.value.contains(one)) && shows(one) && !one.closest('[inert]'))
    const hintOf = (button: Element) => [...button.querySelector('.keys:not(.focused)')?.querySelectorAll('kbd') ?? []].map((key) => key.textContent).join('+')
    const linesNow = () => keysNow().flatMap(({ lines }) => lines.flatMap(({ does, keys }) => keys.split(' | ').map((one) => `${shownKeys(one).join('+')}, ${does}`)))
    const [lines, waits] = [linesNow(), keysNow().map(({ later: how = '' }) => how).join()]
    expect(lines.filter((line) => line.endsWith(', '))).toEqual([])
    const [acts, off] = [pageActs(), buttons.filter((one) => one.getAttribute('aria-disabled') === 'true').map(saysOf)]
    for (const { does, act, goes } of acts) {
      expect(lines.some((line) => line.endsWith(`, ${does}`)) || waits.includes(`, ${does}`), does).toBe(true) // the keys of some wait while one is in a field
      expect(off.includes(does) && buttons.filter((one) => saysOf(one) === does).length === 1, does).toBe(false)
      expect(goes, does).toBe([...HARMS, 'doIt', 'run'].includes(act))
    }
    // and it leaves out none that the page has, also where no button shows it: only what answers something that is
    // open, by Esc, Enter or a button with the key of a second yes, and the levels
    const ofPage = keysNow().filter(({ name }) => /^(This page|What is open here)$/.test(name)).flatMap(({ lines: its }) => its)
    const isAnswer = ({ does, keys }: { does: string; keys: string }) => /^(Escape|Enter|Alt\+\d.*)$/.test(keys) || keys === ACTS.yes && buttons.some((one) => saysOf(one) === does)
    expect(ofPage.filter((line) => !isAnswer(line) && !acts.some(({ does }) => does === line.does))).toEqual([])
    expect(new Set(acts.map(({ does }) => does)).size, acts.map(({ does }) => does).join()).toBe(acts.length)
    const all = buttons.map((button) => ({ button, line: `${hintOf(button)}, ${saysOf(button)}`, isOff: button.getAttribute('aria-disabled') === 'true' }))
    for (const { button, line, isOff } of all) {
      const [keys] = line.split(', ')
      if (!keys || /^Alt\+\d$/.test(keys) || waits.includes(line)) continue
      if (isOff) expect(lines).not.toContain(line)
      // a question over the page has the same act as a button under it, and its key
      else if (keys !== 'Enter' || lines.includes(line)) expect(lines.includes(line) || all.some((other) => other.line !== line && other.line.startsWith(`${keys}, `) && other.button.closest('[role=alertdialog]') && lines.includes(other.line)), line).toBe(true)
      else { // the Enter of one field
        (button.closest('.add-line') ?? button.closest('form, .row'))?.querySelector('input')?.focus()
        expect(linesNow(), `with the focus in the field of “${saysOf(button)}”`).toContain(line)
      }
    }
  })
})
