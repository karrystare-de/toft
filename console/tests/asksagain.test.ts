// No page leaves its reader with a refusal and no way on: whatever it could not ask for, it says why, and
// one press asks for all of it again. A page shows its own failure where the reader is, and once had no
// **Try again** there: it was only for what the shell shows. Every address is opened with its answers away.
import { readdirSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { createApp, h, nextTick, ref } from 'vue'
import { addresses } from './addresses'
import { useAcross } from '../src/across'
import { Failure } from '../src/api'
import { failingHere } from '../src/poll'
import { type Answers, type Asked, close, later, open, refused, settled } from './page'

afterEach(close)
const AWAY = 'the disk is away'

/** `answers`, of which each question gets none until `back()`, or only that it is `refused`. */
function away(answers: Answers, by = () => refused(500, 'DISK_AWAY', AWAY, 'Look at the disk.')) {
  let isAway = true
  const asked = new Set<string>()
  const without = Object.entries(answers).map(([name, answer]) => [name, name.startsWith('POST ') ? answer : (question: Asked) => {
    if (isAway) asked.add(name)
    if (isAway) return by()
    return typeof answer === 'function' ? (answer as (of: Asked) => unknown)(question) : answer
  }])
  return { answers: Object.fromEntries(without) as Answers, asked, back: () => { isAway = false } }
}
type Page = Awaited<ReturnType<typeof open>>
const again = (page: Page) => page.all('button').filter((button) => button.textContent?.includes('Try again'))

it.each(addresses)('$address: says why it has no answer, and asks again at one press', async ({ address, typed, answers }) => {
  const server = away(answers)
  const page = await open(address, server.answers, typed)
  await vi.dynamicImportSettled()
  await settled()
  if (!server.asked.size) return // it asks for nothing of its own
  expect(page.text).toContain(AWAY)
  const box = page.all('dialog .error').length > 0
  expect(again(page).filter((button) => !!button.closest('dialog') === box)).toHaveLength(1)
  // under a box no key of the page works: one that asks for nothing is left first
  if (page.all('dialog').length && !box) await page.press('Escape')
  server.back()
  const button = page.the(box ? 'dialog button' : 'main button', 'Try again')
  button.focus()
  await page.click(button)
  await settled()
  // the button goes, and the focus is on what came in its place
  expect(document.activeElement).not.toBe(document.body)
  if (box) expect(page.the('dialog', '').contains(document.activeElement)).toBe(true)
  expect(page.the(box ? 'dialog' : 'main', '').textContent).not.toContain(AWAY)
  // what no sample answers has the button to itself
  if (!page.text.includes('no answer for') && !box) expect(again(page)).toHaveLength(0)
})

it.each(addresses)('$address: offers nothing where what it asked was refused', async ({ address, typed, answers }) => {
  const server = away(answers, () => refused(404, 'NOT_THERE', 'there is no such thing', 'Look at the list.'))
  const page = await open(address, server.answers, typed)
  await vi.dynamicImportSettled()
  await settled()
  if (server.asked.size) expect(again(page)).toHaveLength(0)
})

it('a box over the page that asks once for what it shows has a way to ask again of its own', () => {
  const src = join(__dirname, '../src')
  const once = readdirSync(src, { recursive: true, encoding: 'utf-8' }).filter((name) => {
    if (!name.endsWith('.vue')) return false
    const text = readFileSync(join(src, name), 'utf-8')
    return /<(FormBox|dialog)\b/.test(text) && /every: \(\) => null,(?:(?!usePoll)[^])*?own: '/.test(text)
  }).map((name) => name.replaceAll('\\', '/')).sort()
  expect(once).toEqual(expect.arrayContaining(['screens/schedule/EntryBox.vue', 'screens/today/RunAbout.vue'])) // so that this has looked
  const without = once.filter((name) => !readFileSync(join(src, name), 'utf-8').includes('act="tryAgain"'))
  expect(without).toEqual(['shell/SearchPalette.vue']) // each letter, and each time it opens, asks anew
})

it('a level that Global got no count of is asked again, and no other', async () => {
  const counts = (level: string) => `/api/levels/${level}/tasks/counts`
  const three = { open: 3, in_progress: 0, waiting: 0, late: 0, to_chase: 0 }
  const server = away({ [counts('acme')]: three })
  const page = await open('/global/tasks', { ...server.answers, [counts('personal')]: { ...three, open: 1 } })
  expect(page.the('.level', 'acme').textContent).toContain('can’t say now: its page says why') // the server's own words may name what it holds
  server.back()
  const asked = page.of('/personal/tasks/counts').length
  await page.press('Alt+T')
  await settled()
  expect(page.the('.level', 'acme').textContent).toContain('3 open')
  expect(page.of('/personal/tasks/counts')).toHaveLength(asked)
})

it('a level that Global still asked as its reader left it is not asked again', async () => {
  await open('/global/tasks') // which levels there are
  const asked = ref<string | null>('late')
  let fail: (why: Failure) => void = () => undefined
  const answered = new Promise<string>((_, no) => { fail = no })
  const line = createApp({ setup: () => { useAcross(() => answered, () => asked.value); return () => h('p') } })
  line.mount(document.createElement('div'))
  asked.value = null
  await nextTick()
  fail(new Failure({ code: 'NO_ANSWER', message: AWAY, hint: 'Look at it.', passing: true }))
  await settled()
  expect(failingHere.size).toBe(0)
  line.unmount()
})

describe('a page that says itself why it has no answer', () => {
  const TASK = '/api/levels/acme/tasks/T'
  it('offers nothing where asking again gives the same', async () => {
    const page = await open('/l/acme/tasks/T', { [TASK]: refused(400, 'NO_SUCH_FORM', 'that is no id', 'Look at it.') })
    expect(page.text).toContain('that is no id')
    expect(again(page)).toHaveLength(0)
  })
  it('has no more to press once it was answered by itself', async () => {
    const server = away({ [TASK]: refused(404, 'TASK_NOT_FOUND', 'no such task', 'Look at the list.') })
    const page = await open('/l/acme/tasks/T', server.answers)
    expect(again(page)).toHaveLength(1)
    server.back()
    await later(16_000)
    expect(page.text).toContain('This task is not here any more')
    expect(again(page)).toHaveLength(0)
  })
})
