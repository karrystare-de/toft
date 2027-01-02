// The look of the console: light, dark, or as the computer has it, which is the default. It is one for
// every level, kept on the server beside whether the menu is folded, and picked at the foot of the menu
// (`shell/LookSwitch.vue`) or with Ctrl+K (`begins.ts`).
//
// The page has it in one place, its `<meta name="color-scheme">`, where the server wrote it before the page
// came (`toft.console.look`), so it is never white first. Every colour goes by that (`colours.css`), and so do
// the browser's own fields and scrollbars. With both words there the browser takes the computer's, and changes
// with it at once, without a word of this file.
//
// The server says it again with what the page asks now and again (`withLook`): so a tab, or another console
// on this computer, has what was picked in the other.
import { computed, shallowRef, watch } from 'vue'
import { isKept, keep, onKept } from './asleft'
import type { Start } from './levels'
import { tellNotDone } from './notices'

/** As it is kept; '' is as the computer has it. */
export type Look = '' | 'light' | 'dark'
export const LOOKS: readonly { look: Look; label: string }[] = [
  { look: 'light', label: 'Light' }, { look: 'dark', label: 'Dark' }, { look: '', label: 'As the computer' },
]
/** The screen of Personal's that has what every level shares, and its name there. */
export const LOOK_AT = ['personal', 'everywhere', 'look'] as const
const BOTH = 'light dark'

const place = () => document.querySelector<HTMLMetaElement>('meta[name=color-scheme]')
const isLook = (said: unknown): said is Look => LOOKS.some(({ look: one }) => one === said)
const written = (): Look => {
  const said = place()?.content
  return isLook(said) ? said : ''
}

const now = shallowRef(written())
export const look = computed(() => now.value)
watch(now, (one) => {
  const its = place()
  if (its) its.content = one || BOTH
}, { flush: 'sync' })

const computers = window.matchMedia('(prefers-color-scheme: dark)')
const computerIsDark = shallowRef(computers.matches)
computers.addEventListener('change', () => { computerIsDark.value = computers.matches })
/** Whether the page is dark now, for what has to be drawn anew then: a canvas, a picture that is made here. */
export const isDark = computed(() => now.value === 'dark' || (now.value === '' && computerIsDark.value))

let picks = 0
/** Have this look from now on, in every level. */
export function pick(one: Look): void {
  picks += 1
  now.value = one
  keep(LOOK_AT[0], LOOK_AT[1], { [LOOK_AT[2]]: one })
}

const NO_PERSONAL = { code: 'LEVEL_NOT_FOUND', message: 'there is no Personal yet, which would keep it', hint: 'Pick it again once there is one.' }
let isAlone = false // its reader was told so: once is enough
onKept(LOOK_AT[0], LOOK_AT[1], (names, failure) => {
  if (!names.includes(LOOK_AT[2])) return
  if (failure && !isAlone) {
    tellNotDone(null, failure.code === NO_PERSONAL.code ? NO_PERSONAL : failure, 'The look', 'kept', { not: 'This look is for this page alone, as it could not be kept' })
  }
  isAlone = !!failure
})

/** `ask`, whose answer says the look that is kept, too: the page goes by it, but for what was picked here
 * since, and for what the server has not said it has. It can't always say it: then nothing changes. */
export function withLook(ask: (signal?: AbortSignal) => Promise<Start>): (signal?: AbortSignal) => Promise<Start> {
  now.value = written() // of the page that begins with this
  isAlone = false
  return async (signal) => {
    const [before, isMine] = [picks, !isKept(...LOOK_AT)]
    const said = await ask(signal)
    if (!isMine && before === picks && isLook(said.look)) now.value = said.look
    return said
  }
}
