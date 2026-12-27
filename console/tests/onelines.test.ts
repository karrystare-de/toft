// What is pasted with line breaks into a field of one line: one rule for every such field, and the page
// says what became of the lines. How a browser puts a text in is made up here (`insertText`).
import { afterEach, beforeEach, expect, it } from 'vitest'
import { carrying, close, hand, open, settled, type ShownPage } from './page'

const TEXT = 'input:not([type]), input[type=text], input[type=search]'
beforeEach(() => {
  document.execCommand = (what: string, _shows?: boolean, text = '') => {
    const field = document.activeElement as HTMLInputElement
    if (what !== 'insertText' || !field.matches(TEXT)) return false
    field.setRangeText(text, field.selectionStart ?? 0, field.selectionEnd ?? 0, 'end')
    return field.dispatchEvent(new Event('input', { bubbles: true }))
  }
})
afterEach(close)
const notice = (page: ShownPage) => page.all('.notice').map((one) => one.textContent ?? '').join()
async function paste(page: ShownPage, name: string, text: string): Promise<{ field: HTMLInputElement; taken: boolean }> {
  const field = page.all<HTMLInputElement>(`${TEXT}, textarea`).find((one) => (one.getAttribute('aria-label') ?? one.labels?.[0]?.textContent ?? '').includes(name)) as HTMLInputElement
  field.focus()
  const { defaultPrevented } = hand('paste', field, carrying([], [], text))
  await settled()
  return { field, taken: defaultPrevented }
}

it('goes in as one line, with one space for each line break and the blanks around it, and says so', async () => {
  const page = await open('/l/acme/artifacts')
  const { field } = await paste(page, 'Filter artifacts', 'Refunds at\r\n    Contoso\n\nAG')
  expect(field.value).toBe('Refunds at Contoso AG')
  expect(notice(page)).toContain('3 lines were pasted as one: this field takes one line.')
  field.setSelectionRange(0, 7)
  hand('paste', field, carrying([], [], 'Returns\nand refunds'))
  await settled()
  expect(field.value).toBe('Returns and refunds at Contoso AG') // where the cursor is, over what is picked
})
it('says nothing of a text of one line, also with the break at its end', async () => {
  const page = await open('/l/acme/artifacts')
  for (const text of ['Refunds', 'Refunds\r\n', '\n\n Refunds \n']) expect((await paste(page, 'Filter artifacts', text)).taken, text).toBe(false)
  expect(notice(page)).toBe('')
})
it('has a comma for each line break where the words of a list have one between them', async () => {
  const plan = { files: [{ title: 'a.pdf', free: null, there: null, same_size: false, asks: false, refused: null, title_refused: null, takes_over: null }], most: 1e9, asks_above: 1e9 }
  const page = await open('/l/acme/library', { 'POST /api/levels/acme/library/plan': plan })
  hand('drop', page.the('h1', 'Library'), carrying([new File(['a'], 'a.pdf')]))
  await settled()
  const { field } = await paste(page, 'Tags', 'oracle\ndwh,\nlake')
  expect(field.value).toBe('oracle, dwh, lake')
  expect(notice(page)).toContain('3 lines were pasted as one, with commas between them.')
})
it('leaves it to a field that takes the lines itself, as one of a call does', async () => {
  const page = await open('/l/acme/artifacts')
  page.the('input[type=search]', 'Filter artifacts').addEventListener('paste', (event) => event.preventDefault())
  const { field } = await paste(page, 'Filter artifacts', 'a\nb')
  expect([field.value, notice(page)]).toEqual(['', ''])
})
it('leaves a field that can’t be typed in, and a text of several lines, as they are', async () => {
  const page = await open('/l/acme/artifacts')
  const { field } = await paste(page, 'Filter artifacts', 'a')
  field.readOnly = true
  expect((await paste(page, 'Filter artifacts', 'a\nb')).taken).toBe(false)
  const area = document.createElement('textarea')
  document.querySelector('main')?.append(area)
  expect(hand('paste', area, carrying([], [], 'a\nb')).defaultPrevented).toBe(false)
  await settled()
  expect(notice(page)).toBe('')
})
