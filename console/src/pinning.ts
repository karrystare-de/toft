// The changes of what is pinned in a level, from wherever they are made: beside a title, in the menu, in "All of
// them". Each is a run with an Undo (`artifacts.views`), and its notice says the key that opens the pin.
import { computed, inject, shallowRef } from 'vue'
import { type Router, useRoute } from 'vue-router'
import type { Failure } from './api'
import { useChanges } from './changes'
import { labelOf, notActive, pageIn } from './levels'
import { lookingFor } from './looking'
import { tell, tellFailure } from './notices'
import { type Kept, lookAgain, type Pin, usePages } from './pages'
import { bodyOf, BY_DIGIT, calledIn, keyOf, pinOf } from './quicks'
import { type Page, pageAt } from './recent'
import { visible } from './text'
import { title, TITLE } from './title'

/** What a change says that it was of. */
interface Made { name: string; place?: number | null }
/** A page that is pinned or taken off: by its address and what it calls itself, or as a list has it. */
export type Of = { page: string; title: string } | Kept
const isKept = (of: Of): of is Kept => 'type' in of

/** The filtered list whose pin is being named (`shell/PinName.vue`). */
export const naming = shallowRef<{ level: string; page: string } | null>(null)
/** A refusal that says what to do here, where the server's own says it for a terminal. */
function refusedAs(failure: Failure): void {
  if (failure.code === 'PINS_FULL') tellFailure({ ...failure, message: 'Twelve are pinned, and more is no shortcut.', hint: 'Take one off first.' })
  // it was taken off elsewhere meanwhile, as somebody wanted here too: that is no failure to them
  else if (failure.code === 'VIEW_NOT_FOUND') tell('Nothing changed: it was so already.')
  else tellFailure(failure)
}

/** What can be done with the pins of `level`. Each says whether it was done. */
export function usePinning(level: () => string | null) {
  const of = () => level() ?? 'personal' // Global has no pin, and no button for one
  const { changeOf, inTurn, makingOf } = useChanges(of, () => lookAgain(of()))
  /** Why nothing can be pinned here: the level is archived. It is said. */
  function cannot(): boolean {
    const why = notActive(of())
    if (why) tell(`${why}.`)
    return !!why
  }
  const pin = async (one: Of): Promise<boolean> => !cannot() && changeOf<Made>(isKept(one) ? keyOf(one) : one.page, ['pages', 'pin'], isKept(one) ? { ...bodyOf(one), ...(one.id === null ? { title: one.name } : {}) } : one, ({ name, place }) => {
    const page = one.page ?? ''
    const isList = page.includes('?')
    const where = place && place <= BY_DIGIT ? `: G ${place} opens it` : ''
    return { text: `Pinned as “${visible(name)}”${where}.`, act: isList ? { label: 'Give it a name', run: () => { naming.value = { level: of(), page } } } : undefined }
  }, refusedAs)
  /** `as`: what the button knows it by that is pressed, when that is no line of a list. */
  const takeOff = async (one: Kept, as = keyOf(one)): Promise<boolean> =>
    !cannot() && changeOf<Made>(as, ['pages', 'unpin'], bodyOf(one), `“${calledIn(one)}” is no longer pinned.`, refusedAs)
  const move = async (one: Pin, place: number): Promise<boolean> =>
    !cannot() && inTurn<Made>(['pages', 'move'], { ...bodyOf(one), place }, `“${calledIn(one)}” is number ${place} now.`, refusedAs)
  /** `name`: '' has it called by its page and its filter again. */
  const rename = (page: string, name: string, refused: (failure: Failure) => void): Promise<boolean> =>
    inTurn<Made>(['pages', 'rename'], { page, name }, (made) => `The pin is called “${visible(made.name)}” ${name ? 'now' : 'again'}.`, refused)
  /** Open the pin of what is gone for good: it says so, goes, and leads to the search. */
  function openGone(one: Pin, router: Router): void {
    const [called, its] = [calledIn(one), of()]
    const text = `“${called}” is gone: it is in no list and not in the trash.`
    const act = { label: 'Look for it', run: () => router.push(lookingFor(pageIn(its, 'search'), one.name.replace(/^personal:/, ''))) }
    if (notActive(its)) tell(text, { act })
    else void changeOf<Made>(keyOf(one), ['pages', 'unpin'], bodyOf(one), () => ({ text, hint: 'Its pin was taken off.', act }), refusedAs)
  }
  /** Forget all that was opened: what is pinned stays. It asks nothing, as its Undo has all of it again. */
  const forget = async (): Promise<boolean> =>
    !cannot() && changeOf<{ forgotten: number }>('recent', ['pages', 'forget'], {}, `Recent of ${visible(labelOf(of()))} is empty. What is pinned stays.`)
  return { pin, takeOff, move, rename, openGone, forget, makingOf, cannot }
}

/** The pin of the page that the caller is part of, for the button beside its title and for the key where that is not
 * there, as in focus mode. `of`: the page that has the title, where it is not the one of the address. `fixed`: why
 * it can't be pinned now, as it is in the trash. */
export function usePagePin({ of = () => undefined, fixed = () => null }: { of?: () => Page | undefined; fixed?: () => string | null | undefined } = {}) {
  const [route, called] = [useRoute(), inject(TITLE, title)]
  const page = computed(() => of() ?? pageAt(route, called.value))
  const level = () => page.value?.level ?? null
  const { pages } = usePages(level, { old: Infinity }) // what the menu knows is enough
  const { pin, takeOff, makingOf } = usePinning(level)
  const its = computed(() => (pages.value && page.value ? pinOf(pages.value, page.value.level, page.value.page) : undefined))
  /** Why it can't be turned now. */
  const cannot = computed(() => {
    if (!page.value) return route.path.startsWith('/global') ? 'Global has no pins: its own pages are all in its menu' : 'This page can’t be pinned'
    const { level: where, page: at, title: name } = page.value
    if (notActive(where) || fixed()) return notActive(where) ?? fixed() ?? null
    if (!pages.value) return 'It is not known yet whether this page is pinned'
    return name === null && !its.value ? 'It is not known yet what this page is called' : makingOf(at)
  })
  function turn(): void {
    if (!page.value || cannot.value) return
    const { page: at, title: name } = page.value
    void (its.value ? takeOff(its.value, at) : pin({ page: at, title: name ?? at }))
  }
  return { page, its, cannot, turn }
}
