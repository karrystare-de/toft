// What is typed in a small form that has no draft on the server, such as another name, a day or a path: by
// whatever way its reader leaves it, it is there again when the form is opened again for the same thing,
// until it is sent or thrown away. It is in the memory of the page that is open and never in the browser's
// storage, so the browser asks before that goes. What is typed hidden is not kept: it goes with the form.
//
// And what every form does while it is being sent, one that has a draft too (`useSending`): the key that
// opened it and the first change of what it says begin the next one, empty and with the cursor in it, so that
// no letter goes to the page beneath. What was sent is sent once. When it is refused after that, both are there.
import { computed, getCurrentInstance, inject, type InjectionKey, nextTick, onBeforeUnmount, onMounted, provide, proxyRefs, reactive, ref, shallowRef, watch } from 'vue'
import { type Failure, failureOf } from './api'
import { useInTurn } from './changes'
import { butFor, copy, fieldsOf, isSame, type Kept, type Lost, type OnItsWay, type Open, placeOf, typedNow, type Unkept } from './keptforms'
import { useGoOn } from './keys'
import { awayFrom, type Notice, notice, tell, tellNotDone, whyIn } from './notices'

// -- sent, and the next one ------------------------------------------------------------------------------

/** What a form is told of one that it sent. */
export interface Sent {
  /** Whether the form still shows it: neither left, nor gone on to the next one. */
  isHere: () => boolean
  /** Whether the form goes with it once it is done, and its reader may be taken to what was made: it is here,
   * and nothing else is to show in its place. Else what says that it was done has the way there. */
  goes: () => boolean
  /** Once it is answered, where what was typed is when it was not done. */
  where?: 'here' | 'kept' | 'gone'
}
/** What a refusal says of a form that was left: `where` is `kept`. */
export const KEPT = 'What you typed is there when you open the form again.'
/** The same of some of what went, by their names. */
export const keptFor = (what: string): string => `What you typed for ${what} is there when you open the form again.`
/** How a notice says that it was not done, once the form shows something else: `“Plan”` was not `added`. */
export interface NotDone { what: string; done: string; not?: string }
/** What came of one: whether it was done, or why not. False: a notice says why already. */
export type Came = boolean | Failure
/** What is sent, for a `change` that says itself what it did, and tells `refused` why it did not: the form says that,
 * as it knows whether its reader is there still. */
export const orWhy = (change: (refused: (why: Failure) => void) => Promise<boolean>) => async (): Promise<Came> => {
  let why: Failure | undefined
  return await change((failure) => { why = failure }) || (why ?? false)
}
interface Sending<Typed> {
  /** The level it is of: what a notice says of it names things, and in another level it names none. */
  level: string | null
  /** What is typed, to have it again. */
  typed: () => Typed
  /** Have the form empty for the next one. */
  empty: () => void
  /** What was changed of it since it was sent, by whatever is no text that is typed, such as a select or a
   * button: what this gives has the next one say that alone. */
  since: () => (() => void) | null
  /** What was sent and refused, while the form shows it no more. Whether it shows it again, or it is there for
   * who opens it. */
  back: (typed: Typed, why: Failure | null) => 'here' | 'kept' | 'gone'
  /** Whether the form stays once what shows here is done: it was typed on, or a refused one waits beside it. */
  stays: () => boolean
  /** `sent` was done, and shows here: the form goes, or shows what it stays for. */
  done: (sent: Typed) => void
  /** It was done, and the form shows it no more. */
  saved?: (sent: Typed) => void
  /** Typed on while it is sent, as the text of one thing is: there is no next one to begin. */
  typesOn?: boolean
  /** What takes the first letter; else the first field of the component. */
  first?: () => HTMLElement | null | undefined
}
const TEXT = 'input:not([type=checkbox], [type=radio], [type=file], [hidden]), textarea'

/** How a form is sent (above). */
export function useSending<Typed>({ level, typed, empty, since, back, stays, done, saved, typesOn, first }: Sending<Typed>) {
  const going = shallowRef<symbol | null>(null)
  const refused = shallowRef<Failure | null>(null)
  const inTurn = useInTurn()
  const me = getCurrentInstance()
  function root(): HTMLElement | null | undefined {
    const its = me?.proxy?.$el as Node | undefined
    return its instanceof HTMLElement ? its : its?.parentElement
  }
  const find = () => first?.() ?? root()?.querySelector<HTMLElement>(TEXT) ?? null
  /** `goesOn`: the next letter goes on at the end of what is there; else it takes the place of that. */
  function pick(field: HTMLElement | null, goesOn = false): void {
    field?.focus()
    if (!(field instanceof HTMLInputElement || field instanceof HTMLTextAreaElement)) return
    if (!goesOn) field.select()
    else if (field.selectionStart !== null) field.setSelectionRange(field.value.length, field.value.length)
  }
  function go(goesOn: boolean): HTMLElement | null {
    const field = find()
    pick(field, goesOn)
    void nextTick(() => { if ([field, document.body].includes(document.activeElement as HTMLElement)) pick(find(), goesOn) }) // it shows what there is now
    return field
  }
  /** To the first field, for another text than the one that is there: that was sent, or it is what the thing has. */
  const toFirst = () => go(false)
  /** To the end of what its reader typed or took there. */
  const toEnd = () => go(true)
  /** What was sent goes its own way, and the form is the next one's. */
  function next(): void {
    going.value = refused.value = null
    empty()
  }
  useGoOn({
    isGoing: () => !typesOn && !!going.value,
    has: (at) => !!root()?.contains(at),
    /** `at`: the text that is about to be changed, which is empty by then. */
    begin(at) {
      next()
      if (at) void nextTick(() => { pick(at.isConnected ? at : find()) })
      else toFirst()
    },
  })
  watch(() => (going.value && !typesOn ? since() : null), (say) => {
    if (!say) return
    next()
    say()
    void nextTick(() => { if (document.activeElement === document.body) find()?.focus() })
  })
  /** Where the next letters go to, which are typed before the answer is here. */
  function toNext(): Element | null {
    if (!typesOn) return toFirst()
    if (!document.activeElement?.matches(TEXT)) find()?.focus()
    return null
  }
  let left = false
  onBeforeUnmount(() => { left = true })

  /** Send what is typed by `work`, which may throw why it was not done. One that is sent after another waits
   * for it. True once it is done and the form went with it: its reader waited, and may be taken to what was made.
   * What was done is for `work` to say: a form that stays gives no true. */
  async function send(work: (one: Sent) => Promise<Came>, { what, done: did, not }: NotDone): Promise<boolean> {
    if (going.value) return false
    const [one, sent, at] = [Symbol(), typed(), document.activeElement]
    going.value = one
    refused.value = null
    const picked = at instanceof HTMLInputElement || at instanceof HTMLTextAreaElement ? [at.selectionStart, at.selectionEnd] as const : null
    const isHere = () => !left && going.value === one
    const told: Sent = { isHere, goes: () => isHere() && !stays() }
    const field = toNext()
    const came = await inTurn(() => work(told)).catch(failureOf)
    const why = typeof came === 'boolean' ? null : came
    if (isHere()) {
      going.value = null
      if (came === true) {
        const goes = !stays()
        done(sent)
        return goes
      }
      refused.value = why
      told.where = 'here'
      await nextTick()
      if (why && field && document.activeElement === field && at instanceof HTMLElement && at.isConnected) {
        at.focus()
        if (picked && picked[0] !== null) (at as HTMLInputElement).setSelectionRange(...picked)
      }
    } else if (came === true) saved?.(sent)
    else {
      const where = told.where = back(sent, why)
      const withKept = (hint: string | null) => [hint, where === 'kept' ? KEPT : ''].filter(Boolean).join(' ')
      const away = awayFrom(level, why?.unsure ? 'what you sent may be done or not.' : 'what you sent was not done.', withKept(whyIn(level)))
      if (why && where !== 'here') tellNotDone({ ...why, message: why.message, hint: withKept(why.hint) }, what, did, not, undefined, away)
    }
    return false
  }
  return { going, refused, send, toFirst, toEnd }
}

// -- what is typed, for who comes back -------------------------------------------------------------------

/** Where a form keeps what is typed in it as it is typed, when that is not here. */
export interface Store<T = Record<string, unknown>> {
  /** The address of that place, which is the form's too: two forms may be of one operation. */
  at: string
  now: () => Partial<T>
  keep: (values: T) => void
  drop: () => void
  /** It is a draft on the server: closing the form keeps it, and only Discard throws it away, with Undo. */
  isDraft?: boolean
  /** What is typed was started: run history has it. It stays for who comes back, until what this gives is
   * called, once it ended well. */
  sent?: () => () => void
}
export interface FormOf<T extends object> {
  /** The level it is of, and which form it is: `documents.new`. */
  level: string | null
  form: string
  /** The thing it is about, for one that there is of each. */
  of?: string
  /** How a sentence calls it: `a new document`. */
  name: string
  /** What its fields say while nothing is typed: of a change, what there is now. */
  begins: () => T
  /** Those that are not kept, and why, beside those that are typed hidden (`HiddenInput.vue` says which). */
  unkept?: () => Readonly<Record<string, Unkept>>
  /** What is in it beside its fields, as the files that it is given, each by a word that is its own. What was typed
   * for others goes in by itself never, as it would be saved with these. */
  holds?: () => readonly string[]
  /** Whether two such words may be of one thing. */
  isOne?: (one: string, other: string) => boolean
  /** Those that are fields by their names themselves, as the settings of a profile. */
  groups?: readonly (keyof T & string)[]
  /** It changes the text of one thing: what is typed while it is sent goes on from that. */
  typesOn?: boolean
  store?: Store<T>
  /** It can go: what it was sent for is done. */
  close: () => void
  first?: () => HTMLElement | null | undefined
}
/** What tells a form from every other one: what was typed in it, and what was refused, is found by this alone.
 * A component that is opened in two ways is two forms, and says so in `form` or in `of`. */
export const addressOf = ({ level, form, of, store }: { level: string | null; form: string; of?: string; store?: { at: string } }): string => store?.at ?? JSON.stringify([level, form, of])
/** Told the name of each field of the form around it that is typed hidden. */
export const HIDES: InjectionKey<(field: string) => void> = Symbol('the form around a hidden field')

/** What the fields of a form say, and what the thing they are about does. `hidden`: those that nothing outside of
 * the form ever says. */
function useFields<T extends object>(begins: () => T, { get, put: set, between, without }: ReturnType<typeof fieldsOf<T>>, hidden: () => readonly string[]) {
  const was = shallowRef<T>(copy(begins())) // what the thing had as its reader began: never what was sent
  const now = reactive(copy(was.value)) as T
  /** What was saved, for as long as the page says of the thing what it `had` before. */
  let over: { had: Partial<T>; now: T } | null = null
  const isTouched = (field: string) => !isSame(get(now, field), get(was.value, field))
  function says(): T {
    const there = begins()
    if (over && between(without(there, hidden()), over.had).length) over = null
    return over?.now ?? there
  }
  /** The fields that nobody typed in say what the thing does. */
  function meets(): void {
    const [there, next] = [says(), copy(was.value)]
    for (const field of between(there, next)) {
      const its = get(there, field)
      if (isTouched(field) && !isSame(get(now, field), its)) continue
      set(next, field, its)
      if (!isSame(get(now, field), its)) set(now, field, its)
    }
    was.value = next
  }
  /** The fields whose thing says something else by now than when its reader began to type. */
  const newer = computed(() => between(says(), was.value).filter(isTouched).map((field) => ({ field, there: get(says(), field) })))
  /** Have what there is in the place of what is typed there, or go on with that. */
  function settle(field: string, takes: boolean): void {
    const [there, next] = [get(says(), field), copy(was.value)]
    set(next, field, there)
    if (takes) set(now, field, there)
    was.value = next
  }
  return {
    was, now, isTouched, meets, newer, settle,
    isTyped: computed(() => between(now, was.value).length > 0),
    /** Say `one`, or what the thing does. */
    show(one: Pick<Kept<T>, 'now' | 'was'> | null): void {
      const there = begins()
      over = null
      was.value = copy({ ...there, ...one?.was })
      Object.assign(now, copy({ ...there, ...one?.now }))
      meets()
    },
    /** `its` was saved, and typed on: the rest is typed since, from that on. The page may still say what it `had`. */
    goOn(had: Partial<T>, its: Partial<T> | undefined): void {
      over = { had, now: { ...begins(), ...its } }
      was.value = copy(says())
    },
  }
}
/** What a form does with one that was refused while it showed something else, and that waits beside it. `leaves`:
 * what is typed in the form, as it may be kept. */
function besides<T extends object>(place: ReturnType<typeof placeOf<T>>, leaves: () => Kept<T> | null, put: (one: Kept<T>) => void, toEnd: () => unknown) {
  return {
    asides: place.all,
    /** Have it in the form, and what is typed there in its place. */
    takeUp(one: Kept<T>): void {
      const mine = leaves()
      place.amend(one.id, () => mine)
      put({ ...one, with: undefined }) // its reader says where it goes
      toEnd()
    },
    throwAway: (one: Kept<T>) => place.drop(one.id),
  }
}

export type Form<T extends object = Record<string, unknown>> = ReturnType<typeof useForm<T>>
/** The fields of a form, with what was typed in them when it was left (above). */
export function useForm<T extends object>({ level, form, of, name, begins, unkept = () => ({}), holds = () => [], isOne = (one, other) => one === other, groups, typesOn, store, close, first }: FormOf<T>) {
  const fields = fieldsOf<T>(groups)
  const { get, put: set, between, without } = fields
  const typedHidden = new Set<string>()
  provide(HIDES, (field) => {
    if (get(now, field) === undefined) throw new Error(`the form ${form} has no field ${field}`)
    typedHidden.add(field)
  })
  const whyNot = (field: string): Unkept => (typedHidden.has(field) ? 'hidden' : unkept()[field] ?? 'hidden')
  const hidden = () => [...new Set([...typedHidden, ...Object.keys(unkept())])]
  const { was, now, isTouched, isTyped, meets, newer, settle, show, goOn } = useFields(begins, fields, hidden)
  let id = Symbol(form)
  let sent: T | null = null // all of what is on its way and shows here, hidden or not
  let went: Kept['with'] // what that which shows here went with, once it was refused
  const isBack = ref(false) // it shows what was typed before it was opened
  const lacks = shallowRef<Lost>(null) // what was typed, and is not kept
  const turn = ref(0) // of what it shows, for a part that keeps a text of its own: another turn is another one

  // -- what goes out of it, and comes back
  const place = placeOf<T>(addressOf({ level, form, of, store }), store && {
    now: store.now, keep: store.keep,
    // one that is typed on is in the store with that
    has: (one) => (typesOn ? Object.keys(store.now()).length > 0 : !between({ ...one.was, ...store.now() }, one.now).length),
  })
  const fits = (one: Kept<T> | Kept) => !one.with || holds().every((its) => one.with?.some((other) => isOne(its, other)))
  const isTypedOn = () => !!typesOn && !!sent && between(now, sent).length > 0
  const isOnItsWay = () => !!going.value && !!sent && !between(now, sent).length
  function lost(): Lost {
    const typed = hidden().filter(isTouched)
    if (!typed.length) return lacks.value
    const how = going.value && sent && typed.every((field) => isSame(get(now, field), get(sent as T, field))) ? 'sent' : 'gone'
    const before = how === 'gone' && lacks.value?.how === 'gone' ? lacks.value.what : []
    return { how, what: [...new Set([...before, ...typed.map(whyNot)])] }
  }
  /** Say what comes of what is typed, by what it is for, which is said in no other level. */
  function sayOf(typed: 'you typed' | 'you typed hidden', end: string, act?: Notice['act']): void {
    tell(`What ${typed} for ${name} ${end}`, { act, on: awayFrom(level, `what ${typed} ${end}`) })
  }
  /** What is typed, as it may be kept: nothing else makes what goes out of the form, so nothing that is typed
   * hidden does, on either side. Null: nothing else is typed. */
  function bare(): Kept<T> | null {
    const [its, had] = [without(now, hidden()), without(was.value, hidden())]
    return between(its, had).length ? { id, now: its, was: had, why: refused.value, lost: lost(), with: went } : null
  }
  /** The same, of what goes with its reader. What is on its way comes back by itself. */
  function leaves(): Kept<T> | null {
    if (!isTyped.value || isOver || isOnItsWay()) return null
    const one = bare()
    if (!one && lost()?.what.includes('history')) sayOf('you typed', 'is not kept: run history does not keep it.')
    else if (!one) sayOf('you typed hidden', 'is not kept.')
    return one
  }
  /** Have the form say `one`, or what it begins with. */
  function put(one: Kept<T> | null): void {
    id = one?.id ?? Symbol(form)
    sent = going.value = null
    went = one?.with
    show(one)
    refused.value = one?.why ?? null
    lacks.value = one?.lost ?? null
    isBack.value = !!one
    turn.value += 1
  }
  /** What was sent is saved, and typed on. What went with it hidden is done with. */
  function saved({ one, there }: OnItsWay<T>): void {
    for (const field of hidden()) if (sent && isSame(get(now, field), get(sent, field))) set(now, field, get(begins(), field))
    goOn(there, one?.now)
    if (lacks.value?.how === 'sent') lacks.value = null
    sent = null
  }

  /** What is typed hidden did what it was for, as a call that has it began: it is in the page no longer. */
  function forgetHidden(): void {
    lacks.value = lost()
    for (const field of typedHidden) for (const all of [now, sent]) if (all) set(all, field, get(begins(), field))
  }

  let isOver = false // what it shows was sent and done, and its store has it still
  const sending = useSending<OnItsWay<T>>({
    level,
    typed() {
      sent = copy(now)
      return { id, one: bare(), there: without(begins(), hidden()) }
    },
    empty: () => { put(null) },
    since() {
      const its = sent ? between(now, sent).map((field) => [field, copy(get(now, field))] as const) : []
      return its.length ? () => { for (const [field, value] of its) set(now, field, value) } : null
    },
    back: ({ one }, why) => (one ? place.back({ ...one, why }) : 'gone'),
    saved: (one) => { place.done(one, (its, had) => between(its, had).length > 0) },
    stays: () => isTypedOn() || place.all.value.length > 0,
    done(one) {
      if (isTypedOn()) return saved(one)
      const next = place.take() // refused while this one was typed
      if (next) return put(next)
      if (store) {
        store.sent?.()
        isOver = true
      } else put(null) // one that stays open is the next one's
      close()
    },
    typesOn,
    first,
  })
  const { refused, going } = sending
  watch([() => JSON.stringify(begins()), going], () => { if (!going.value) meets() })

  const forget = () => { put(null) }
  /** What that went with which it shows, once it was refused (`Kept.with`). */
  const cameWith = (): readonly string[] => went ?? []
  /** What it says goes its own way in parts, as files do that are copied one after the other, and the form is the
   * next one's. What this gives has what `part` leaves of it back, for those (`which`) that were refused, or are not
   * given yet. */
  function letGo(): (which: readonly string[], part: (its: Partial<T>) => Partial<T>) => 'here' | 'kept' | 'gone' {
    const one = bare()
    forget()
    return (which, part) => {
      const now = one && part(copy(one.now))
      return now && between(now, one.was).length ? place.back({ ...one, id: Symbol(form), now, with: which }) : 'gone'
    }
  }
  /** Something came into it as it was empty, also as it opens: what goes with other things waits beside it from now on,
   * and what goes with this is in it. */
  function meetsFirst(): void {
    const one = went && bare()
    if (!one || fits(one)) return
    place.leave(one)
    forget()
    const its = place.all.value.find((other) => other.with && fits(other))
    if (its && place.drop(its.id)) put(its)
  }
  function startOver(): void {
    forget()
    sending.toFirst()
  }

  // -- opened, and left
  const mine: Open = {
    id: () => id, isFree: (one) => !isTyped.value && !going.value && fits(one), put: (one) => { put(one as Kept<T>) },
    shows: (one) => isTyped.value && !between(without(now, hidden()), one.now as Partial<T>).length && fits(one),
    refuse: (why) => { if (!going.value) refused.value = why }, saved: (one) => { saved(one as OnItsWay<T>) },
  }
  place.opened(mine)
  const stored = store?.now() ?? {}
  if (Object.keys(stored).length) {
    const what = place.lacks() ?? [...new Set(Object.values(unkept()))]
    put({ id, now: { ...begins(), ...stored }, was: begins(), why: null, lost: what.length ? { how: 'gone', what } : null })
  }
  const last = isBack.value ? undefined : place.take() // it is in one place at a time: here, until this is left
  if (last) put(last)
  if (store) {
    watch(now, () => {
      isOver = false
      const one = bare()
      if (one) store.keep(one.now as T)
      else store.drop()
    }, { deep: true })
  } else watch(isTyped, (is) => { typedNow[is ? 'add' : 'delete'](mine) }, { immediate: true, flush: 'sync' })
  onMounted(() => { if (last) void nextTick(sending.toEnd) }) // a dialog around it opens later, and has the focus go to its first field
  onBeforeUnmount(() => {
    place.closed(mine)
    if (store) place.left(lost()?.what ?? [])
    const one = leaves()
    for (const field of hidden()) set(now, field, '')
    sent = null
    if (!one || store?.isDraft) return
    if (!store) place.leave(one)
    const act = { label: 'Discard', run: () => { if (store) store.drop(); else place.drop(one.id) } }
    if (!notice.value?.failed) sayOf('you typed', `is kept${butFor(one.lost?.how === 'gone' ? one.lost.what : [])}, and not saved. Open it again to go on.`, act)
  })
  return proxyRefs({ now, was, turn, isTyped, isBack, lacks, newer, settle, forget, forgetHidden, cameWith, letGo, meetsFirst, startOver, ...besides(place, leaves, put, sending.toEnd), ...sending })
}

/** How a form is sent whose draft the server keeps, of the one `form` that a level has: `text` is what is
 * typed (null: nothing) and `type` has it say something else. */
export function useDrafted<T extends object>({ level, form, text, type, typesOn, close, first }: Pick<FormOf<T>, 'level' | 'form' | 'typesOn' | 'close' | 'first'> & { text: () => T | null; type: (text: T | null) => void }) {
  const { get, between } = fieldsOf<T>()
  const place = placeOf<T>(JSON.stringify([level, form]), {
    now: () => text() ?? {}, keep: type, has: (one) => !!text() && (!!typesOn || !between(text() ?? {}, one.now).length),
  })
  let id = Symbol(form)
  let sent: T | null = null
  const isTypedOn = () => !!typesOn && !!text() && !isSame(text(), sent)
  const kept = (its: T): Kept<T> => ({ id, now: copy(its), was: {}, why: sending.refused.value, lost: null })
  const sending = useSending<Kept<T> | null>({
    level,
    typed() {
      sent = copy(text())
      return sent && kept(sent)
    },
    empty() {
      id = Symbol(form)
      type(null)
    },
    since() {
      const its = text()
      const other = its && sent ? between(its, sent).map((field) => [field, get(its, field)]) : []
      return other.length ? () => { type(copy(Object.fromEntries(other) as T)) } : null
    },
    back: (one, why) => (one ? place.back({ ...one, why }) : 'gone'),
    stays: () => isTypedOn() || place.all.value.length > 0,
    done() {
      const [next] = place.all.value
      if (isTypedOn()) return
      if (next) its.takeUp(next)
      else close()
    },
    typesOn, first,
  })
  const mine: Open = {
    id: () => id, isFree: () => !text() && !sending.going.value, shows: (one) => !!text() && !between(text() ?? {}, one.now as Partial<T>).length,
    put(one) {
      id = one.id
      sending.going.value = null
      type(one.now as T)
      sending.refused.value = one.why
    },
    refuse: (why) => { if (!sending.going.value) sending.refused.value = why }, saved: () => undefined,
  }
  place.opened(mine)
  onBeforeUnmount(() => { place.closed(mine) })
  /** What is typed goes in the place of the one that is taken up; what is on its way comes back by itself. */
  function leaves(): Kept<T> | null {
    const now = sending.going.value && isSame(text(), sent) ? null : text()
    return now && kept(now)
  }
  const its = besides(place, leaves, (one) => { mine.put(one as Kept) }, sending.toEnd)
  return proxyRefs({ ...sending, ...its })
}
/** Say to the form around that `field` of it is typed hidden, so that it is not kept. */
export function useHidden(field: string): void {
  inject(HIDES, undefined)?.(field)
}
/** How a sentence calls the form that says `title`. */
export const calledBy = (title: string): string => (/^New\b/.test(title) ? `a ${title.charAt(0).toLowerCase()}${title.slice(1)}` : `“${title}”`)
