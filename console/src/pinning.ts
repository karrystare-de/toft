// The changes of what is pinned in a level, from wherever they are made: beside a title, in the menu, in "All of
// them". Each is a run with an Undo (`artifacts.views`), and its notice says the key that opens the pin.
import { computed, inject, shallowReactive, shallowRef } from 'vue'
import { type Router, useRoute } from 'vue-router'
import { Failure } from './api'
import { useChanges } from './changes'
import { labelOf, notActive, pageIn } from './levels'
import { lookingFor } from './looking'
import { awayFrom, failedFrom, NAMES_NOTHING, nextAct, show, tell, tellFailure } from './notices'
import { type Kept, lookAgain, type Pin, usePages } from './pages'
import { bodyOf, BY_DIGIT, calledIn, keyOf, pinOf } from './quicks'
import { type Page, pageAt } from './recent'
import { visible } from './text'
import { title, TITLE } from './title'

/** What a change says that it was of: an artifact, or the page at its address as the level keeps it. */
interface Made { name: string; page?: string; place?: number | null }
/** A page that is pinned or taken off: by its address and what it calls itself, or as a list has it. */
export type Of = { page: string; title: string } | Kept
const isKept = (of: Of): of is Kept => 'type' in of

/** The filtered list whose pin is being named (`shell/PinName.vue`). */
export const naming = shallowRef<{ level: string; page: string } | null>(null)
/** What a page is kept as, by its level and its own address, where a filter in that names what is gone: the level
 * keeps the page without it (`toft/artifacts/addresses.py`), and only its answer says so. What is gone may be back. */
const keptAs = shallowReactive(new Map<string, string>())
const atOf = ({ level, page }: Pick<Page, 'level' | 'page'>): string => keptAs.get(`${level} ${page}`) ?? page
/** `as`: what the level said last that it keeps `page` as. */
function hearAs(level: string, page: string, as: string): void {
  if (as === page) keptAs.delete(`${level} ${page}`)
  else keptAs.set(`${level} ${page}`, as)
}
/** A refusal that says what to do here, where the server's own says it for a terminal. Over another level it says
 * of which one it is. */
const refusedIn = (level: string) => (failure: Failure): void => {
  if (failure.code === 'PINS_FULL') {
    const hint = 'Take one off first.'
    show({ text: 'Twelve are pinned, and more is no shortcut.', hint, on: awayFrom(level, 'twelve are pinned, and more is no shortcut.', hint), failed: true })
  }
  // it was taken off elsewhere meanwhile, as somebody wanted here too: that is no failure to them
  else if (failure.code === 'VIEW_NOT_FOUND') tell('Nothing changed: it was so already.', { on: awayFrom(level, 'nothing changed, as it was so already.') })
  else tellFailure(failure, undefined, failedFrom(level, 'a pin was not changed.')) // it may say a name
}

/** What can be done with the pins of `level`. Each takes the level as it is begun, and hands it on: to its question,
 * its notice and what that offers, and to its Undo. Another may be open by then. Each says whether it was done. */
export function usePinning(level: () => string | null) {
  const begin = () => level() ?? 'personal' // Global has no pin, and no button for one
  const { changeOf, inTurn, makingOf } = useChanges(begin, lookAgain)
  /** Why nothing can be pinned here: the level is archived. It is said. */
  function cannot(its = begin()): boolean {
    const why = notActive(its)
    if (why) tell(`${why}.`, { on: NAMES_NOTHING })
    return !!why
  }
  async function pin(one: Of): Promise<boolean> {
    const its = begin()
    if (cannot(its)) return false
    const body = !isKept(one) ? one : { ...bodyOf(one), ...(one.id === null ? { title: one.name } : {}) }
    return changeOf<Made>(isKept(one) ? keyOf(one) : one.page, ['pages', 'pin'], body, ({ name, place, page = '' }) => {
      if (page && one.page) hearAs(its, one.page, page)
      const where = place && place <= BY_DIGIT ? `: G ${place} opens it` : ''
      return {
        text: `Pinned as “${visible(name)}”${where}.`,
        act: page.includes('?') ? nextAct('Give it a name', () => { naming.value = { level: its, page } }) : undefined,
      }
    }, refusedIn(its))
  }
  /** `as`: what the button knows it by that is pressed, when that is no line of a list. */
  async function takeOff(one: Kept, as = keyOf(one)): Promise<boolean> {
    const its = begin()
    return !cannot(its) && changeOf<Made>(as, ['pages', 'unpin'], bodyOf(one), `“${calledIn(one)}” is no longer pinned.`, refusedIn(its))
  }
  async function move(one: Pin, place: number): Promise<boolean> {
    const its = begin()
    return !cannot(its) && inTurn<Made>(['pages', 'move'], { ...bodyOf(one), place }, `“${calledIn(one)}” is number ${place} now.`, refusedIn(its))
  }
  /** `name`: '' has it called by its page and its filter again. */
  const rename = (page: string, name: string, refused: (failure: Failure) => void): Promise<boolean> =>
    inTurn<Made>(['pages', 'rename'], { page, name }, (made) => `The pin is called “${visible(made.name)}” ${name ? 'now' : 'again'}.`,
      (failure) => refused(failure.code === 'VIEW_NOT_FOUND' ? new Failure({ ...failure, message: 'this list is pinned no more', hint: 'Pin it again, and then give it a name.' }) : failure))
  /** Open the pin of what is gone for good: it says so, goes, and leads to the search. */
  function openGone(one: Pin, router: Router): void {
    const [called, its] = [calledIn(one), begin()]
    const text = `“${called}” is gone: it is in no list and not in the trash.`
    const act = nextAct('Look for it', () => router.push(lookingFor(pageIn(its, 'search'), one.name.replace(/^personal:/, ''))))
    if (notActive(its)) tell(text, { act, on: awayFrom(its, 'a pin led to what is gone for good.') })
    else void changeOf<Made>(keyOf(one), ['pages', 'unpin'], bodyOf(one), () => ({ text, hint: 'Its pin was taken off.', act }), refusedIn(its))
  }
  /** Forget all that was opened: what is pinned stays. It asks nothing, as its Undo has all of it again. */
  async function forget(): Promise<boolean> {
    const its = begin()
    return !cannot(its) && changeOf<{ forgotten: number }>('recent', ['pages', 'forget'], {}, `Recent of ${visible(labelOf(its))} is empty. What is pinned stays.`, refusedIn(its))
  }
  return { pin, takeOff, move, rename, openGone, forget, makingOf, cannot }
}

/** The pin of the page that the caller is part of, for the button beside its title and for the key where that is not
 * there, as in focus mode. `of`: the page that has the title, where it is not the one of the address. `fixed`: why
 * it can't be pinned now, as it is in the trash. */
export function usePagePin({ of = () => undefined, fixed = () => null }: { of?: () => Page | undefined; fixed?: () => string | null | undefined } = {}) {
  const [route, called] = [useRoute(), inject(TITLE, title)]
  const page = computed(() => of() ?? pageAt(route, called.value))
  const level = () => page.value?.level ?? null
  const { pages } = usePages(level)
  const { pin, takeOff, makingOf } = usePinning(level)
  const its = computed(() => (pages.value && page.value ? pinOf(pages.value, page.value.level, atOf(page.value)) : undefined))
  /** Why it can't be turned now. */
  const cannot = computed(() => {
    if (!page.value) return route.path.startsWith('/global') ? 'Global has no pins: its own pages are all in its menu' : 'This page can’t be pinned'
    const { level: where, page: at, title: name } = page.value
    if (notActive(where) || fixed()) return notActive(where) ?? fixed() ?? null
    if (!pages.value) return 'It is not known yet whether this page is pinned'
    return name === null && !its.value ? 'There is nothing here to pin' : makingOf(at)
  })
  function turn(): void {
    if (!page.value || cannot.value) return
    const { page: at, title: name } = page.value
    void (its.value ? takeOff(its.value, at) : pin({ page: at, title: name ?? at }))
  }
  return { page, its, cannot, turn }
}
