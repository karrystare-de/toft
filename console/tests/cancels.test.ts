// What closes a dialog: the browser's own `cancel` of that dialog, which Esc gives it, and nothing that comes
// up from inside it. A file input says `cancel` too, as its picker is closed with nothing picked, and that one
// bubbles: the form around it stays, with all it was given.
import { afterEach, describe, expect, it } from 'vitest'
import { SAMPLES } from './addresses'
import { REAL } from './answers'
import { filesWith } from './buttons'
import { later, open, settled, type ShownPage } from './page'
import { leave } from './states'

afterEach(leave)
const DIALOGS: [name: string, file: string, address: string, opens: (page: ShownPage) => Promise<void>][] = [
  ['a form that takes files', 'components/FormBox.vue', 'library', (page) => page.press('Alt+N')],
  ['quick capture', 'components/FormBox.vue', 'library', (page) => page.press('Ctrl+Shift+Space')],
  ['a question', 'components/ConfirmBox.vue', 'storage/trash', (page) => page.click(page.button('Empty the trash…'))],
  ['the keys of a page', 'shell/KeySheet.vue', 'library', (page) => page.press('F1')],
  ['the search', 'shell/SearchPalette.vue', 'library', (page) => page.press('Ctrl+K')],
]
const show = (address: string) => open(`/l/acme/${address}`, { ...SAMPLES[address]?.answers, '/api/levels/acme/inbox': REAL.inbox })
const onTop = (page: ShownPage) => page.all<HTMLDialogElement>('dialog[open]').at(-1)

describe('the picker of a file input that is closed with nothing picked', () => {
  it.each(DIALOGS)('leaves %s as it is', async (_, file, address, opens) => {
    const page = await show(address)
    await opens(page)
    await later(500)
    const box = onTop(page)
    expect(box, file).toBeTruthy()
    const inside = box?.querySelector('input[type=file]') ?? box?.querySelector('input, button')
    inside?.dispatchEvent(new Event('cancel', { bubbles: true }))
    await settled()
    expect(onTop(page) === box, 'it is there still').toBe(true)
    const its = new Event('cancel', { cancelable: true })
    box?.dispatchEvent(its)
    await settled()
    expect([onTop(page) === box, its.defaultPrevented]).toEqual([false, true])
  })
  it('was tried in every dialog that there is', () => {
    expect(filesWith(/<dialog\b/).sort()).toEqual([...new Set(DIALOGS.map(([, file]) => file))].sort())
  })
})
