// What is typed in a small form that has no draft on the server, such as another name, a day or a path: by
// whatever way its reader leaves it, it is there again when the form is opened again for the same thing,
// until it is sent or thrown away. It is in the memory of the page that is open and never in the browser's
// storage, so the browser asks before that goes. What is typed hidden is not kept: it goes with the form.
//
// And what every form does while it is being sent, one that has a draft too (`useSending`): the key that
// opened it and the first letter begin the next one, empty and with the cursor in it, so that no letter goes
// to the page beneath. What was sent is sent once. When it is refused after that, both are there.
import { computed, getCurrentInstance, nextTick, onBeforeUnmount, onMounted, proxyRefs, reactive, ref, shallowReactive, shallowRef, watch } from 'vue'
import { type Failure, failureOf } from './api'
import { useInTurn } from './changes'
import { useGoOn } from './keys'
import { notice, tell, tellNotDone } from './notices'
import { askBeforeLosing } from './unsaved'

// -- sent, and the next one ------------------------------------------------------------------------------

/** What a form is told of one that it sent. */
export interface Sent {
  /** Whether the form still shows it: neither left, nor gone on to the next one. */
  isHere: () => boolean
  /** Once it is answered, where what was typed is when it was not done. */
  where?: 'here' | 'kept' | 'gone'
}
/** What a refusal says of a form that was left: `where` is `kept`. */
export const KEPT = 'What you typed is there when you open the form again.'
/** How a notice says that it was not done, once the form shows something else: `“Plan”` was not `added`. */
export interface NotDone { what: string; done: string; not?: string }
/** What came of one: whether it was done, or why not. False: a notice says why already. */
export type Came = boolean | Failure
interface Sending<Typed> {
  /** What is typed, to have it again. */
  typed: () => Typed
  /** Have the form empty for the next one. */
  empty: () => void
  /** What was sent and refused, while the form shows it no more. Whether it shows it again, or it is there for
   * who opens it. */
  back: (typed: Typed, why: Failure | null) => 'here' | 'kept' | 'gone'
  /** `sent` was done, and shows here: the form can go. Whether it went. */
  done: (sent: Typed) => boolean
  /** Typed on while it is sent, as the text of one thing is: there is no next one to begin. */
  typesOn?: boolean
  /** What takes the first letter; else the first field of the component. */
  first?: () => HTMLElement | null | undefined
}
const TEXT = 'input:not([type=checkbox], [type=radio], [type=file], [hidden]), textarea'

/** How a form is sent (above). */
export function useSending<Typed>({ typed, empty, back, done, typesOn, first }: Sending<Typed>) {
  const going = shallowRef<symbol | null>(null)
  const refused = shallowRef<Failure | null>(null)
  const inTurn = useInTurn()
  const me = getCurrentInstance()
  function root(): HTMLElement | null | undefined {
    const its = me?.proxy?.$el as Node | undefined
    return its instanceof HTMLElement ? its : its?.parentElement
  }
  /** Whether what is typed now is for this form: it has the focus, or nothing has it. */
  const hasFocus = () => document.activeElement === document.body || !!root()?.contains(document.activeElement)
  function toFirst(): HTMLElement | null {
    const find = () => first?.() ?? root()?.querySelector<HTMLElement>(TEXT) ?? null
    const pick = (field: HTMLElement | null) => {
      field?.focus()
      if (field instanceof HTMLInputElement || field instanceof HTMLTextAreaElement) field.select() // the next letter takes its place
    }
    const field = find()
    pick(field)
    void nextTick(() => { if ([field, document.body].includes(document.activeElement as HTMLElement)) pick(find()) }) // it shows what there is now
    return field
  }
  /** What was sent goes its own way, and the form is the next one's. */
  function goOn(): void {
    if (!going.value) return
    going.value = refused.value = null
    empty()
    toFirst()
  }
  useGoOn(() => !typesOn && !!going.value && hasFocus(), goOn)
  /** Where the next letters go to, which are typed before the answer is here. */
  function toNext(): Element | null {
    if (!typesOn) return toFirst()
    if (!document.activeElement?.matches(TEXT)) (first?.() ?? root()?.querySelector<HTMLElement>(TEXT))?.focus()
    return null
  }
  let left = false
  onBeforeUnmount(() => { left = true })

  /** Send what is typed by `work`, which may throw why it was not done. One that is sent after another waits
   * for it. True once it is done and the form went with it: its reader waited, and may be taken to what was made. */
  async function send(work: (one: Sent) => Promise<Came>, { what, done: did, not }: NotDone): Promise<boolean> {
    if (going.value) return false
    const [one, was, at] = [Symbol(), typed(), document.activeElement]
    going.value = one
    refused.value = null
    const picked = at instanceof HTMLInputElement || at instanceof HTMLTextAreaElement ? [at.selectionStart, at.selectionEnd] as const : null
    const isHere = () => !left && going.value === one
    const told: Sent = { isHere }
    const field = toNext()
    const came = await inTurn(() => work(told)).catch(failureOf)
    const why = typeof came === 'boolean' ? null : came
    if (isHere()) {
      going.value = null
      if (came === true) return done(was)
      refused.value = why
      told.where = 'here'
      await nextTick()
      if (why && field && document.activeElement === field && at instanceof HTMLElement && at.isConnected) {
        at.focus()
        if (picked && picked[0] !== null) (at as HTMLInputElement).setSelectionRange(...picked)
      }
    } else if (came !== true) {
      const where = told.where = back(was, why)
      const again = where === 'kept' ? KEPT : ''
      if (why && where !== 'here') tellNotDone({ ...why, message: why.message, hint: [why.hint, again].filter(Boolean).join(' ') }, what, did, not)
    }
    return false
  }
  return { going, refused, send, goOn, toFirst }
}

// -- what is typed, for who comes back -------------------------------------------------------------------

/** Where a form keeps what is typed in it as it is typed, when that is not here. */
export interface Store<T = Record<string, unknown>> {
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
  /** Those that are typed hidden. */
  hidden?: readonly string[] | (() => readonly string[])
  /** Those that are fields by their names themselves, as the settings of a profile. */
  groups?: readonly (keyof T & string)[]
  /** It changes the text of one thing: what is typed while it is sent goes on from that. */
  typesOn?: boolean
  store?: Store<T>
  /** It can go: what it was sent for is done. */
  close: () => void
  first?: () => HTMLElement | null | undefined
}
interface Kept<T> { now: T; was: T; why: Failure | null; hid: boolean }
interface Place { kept: Kept<object> | null; aside: Kept<object>[] }
interface Open { isFree: () => boolean; put: (one: Kept<object>) => void }

const places = shallowReactive(new Map<string, Place>())
const open = new Map<string, Open[]>()
const typedNow = shallowReactive(new Set<object>()) // the forms that are open with something typed
askBeforeLosing(() => typedNow.size > 0 || places.size > 0)

const copy = <T>(of: T): T => JSON.parse(JSON.stringify(of)) as T
/** A field that is not there says nothing, as an empty one does. */
const isSame = (one: unknown, other: unknown) => JSON.stringify(one ?? '') === JSON.stringify(other ?? '')
const NOTHING: Place = { kept: null, aside: [] }
function set(key: string, { kept, aside }: Place): void {
  if (kept || aside.length) places.set(key, { kept, aside })
  else places.delete(key)
}

export type Form<T extends object = Record<string, unknown>> = ReturnType<typeof useForm<T>>
/** The fields of a form, with what was typed in them when it was left (above). */
export function useForm<T extends object>({ level, form, of, name, begins, hidden: isHid = [], groups = [], typesOn, store, close, first }: FormOf<T>) {
  const key = JSON.stringify([level, form, of])
  const at = () => places.get(key) ?? NOTHING
  const was = shallowRef<T>(copy(begins()))
  const now = reactive(copy(was.value)) as T
  // a field by its name, and one of a group as `settings.host`
  type Fields = Record<string, unknown>
  const isGroup = (field: string) => (groups as readonly string[]).includes(field)
  const namesIn = (...all: T[]) => [...new Set(all.flatMap((one) => Object.entries(one).flatMap(([field, value]) => (isGroup(field) ? Object.keys(value as Fields).map((part) => `${field}.${part}`) : [field]))))]
  const partsOf = (field: string) => { const [group = '', ...part] = field.split('.'); return [group, part.join('.')] as const }
  function valueIn(all: T, field: string): unknown {
    const [group, part] = partsOf(field)
    return isGroup(group) ? ((all as Fields)[group] as Fields)[part] : (all as Fields)[field]
  }
  function setIn(all: T, field: string, value: unknown): void {
    const [group, part] = partsOf(field)
    const its = isGroup(group) ? (all as Fields)[group] as Fields : all as Fields
    its[isGroup(group) ? part : field] = copy(value ?? '')
  }
  const hidden = () => (typeof isHid === 'function' ? isHid() : isHid)
  const isTouched = (field: string) => !isSame(valueIn(now, field), valueIn(was.value, field))
  const isTyped = computed(() => namesIn(now, was.value).some(isTouched))
  const isBack = ref(false) // it shows what was typed before it was opened
  const lacks = ref(false) // something that was typed hidden, and is not kept
  const turn = ref(0) // of what it shows, for a part that keeps a text of its own: another turn is another one

  let sent: { now: T; there: T } | null = null // while it is typed on: what is on its way, and what there was then
  const sending = useSending<Kept<T>>({
    typed() {
      sent = { now: copy(now), there: copy(begins()) }
      return { now: copy(now), was: copy(was.value), why: null, hid: hidden().some(isTouched) }
    },
    empty: () => put(null),
    back(one, why) {
      const again = shown({ ...one, why })
      if (!again) return 'gone'
      if (typesOn && at().kept) return 'kept' // it was typed on before it was left: that has this too
      const free = open.get(key)?.findLast((other) => other.isFree())
      const isAlone = !open.get(key)?.length && !at().kept && !Object.keys(store?.now() ?? {}).length
      if (free) free.put(again)
      else if (!isAlone) set(key, { ...at(), aside: [...at().aside, again] })
      else if (store) store.keep(again.now)
      else set(key, { ...at(), kept: again })
      return free ? 'here' : 'kept'
    },
    done(one) {
      if (typesOn && !store && !isSame(now, one.now)) {
        was.value = isSame(begins(), sent?.there) ? one.now : copy(begins()) // it is saved: the page may say so already
        return false
      }
      const [next, ...others] = at().aside
      if (!next) {
        if (!store) put(null)
        store?.sent?.()
        isOver = true
        close()
        return true
      }
      set(key, { ...at(), aside: others }) // refused while this one was typed
      put(next as Kept<T>)
      return false
    },
    typesOn,
    first,
  })
  const { refused, going } = sending
  let isOver = false // what it shows was sent and done

  /** `one` without what is hidden; null when that was all. */
  function shown(one: Kept<T>): Kept<T> | null {
    const bare = { ...one, now: { ...one.now, ...Object.fromEntries(hidden().map((field) => [field, (one.was as Fields)[field]])) } }
    return isSame(bare.now, bare.was) ? null : bare
  }
  /** Have the form say `one`, or what it begins with. */
  function put(one: Kept<T> | null): void {
    was.value = copy(one?.was ?? begins())
    Object.assign(now, copy(one?.now ?? was.value))
    refused.value = one?.why ?? null
    lacks.value = !!one?.hid
    isBack.value = !!one
    turn.value += 1
    meets(begins())
  }
  /** What there is now is `there`: the fields that nobody typed in say it. */
  function meets(there: T): void {
    const next = copy(was.value)
    for (const field of namesIn(now, was.value, there)) {
      const its = valueIn(there, field)
      if (isTouched(field) && !isSame(valueIn(now, field), its)) continue
      setIn(next, field, its)
      if (!isSame(valueIn(now, field), its)) setIn(now, field, its)
    }
    was.value = next
  }
  watch([() => JSON.stringify(begins()), going], () => { if (!going.value) meets(begins()) })
  /** The fields whose thing says something else by now than when its reader began to type. */
  const newer = computed(() => {
    const there = begins()
    return namesIn(now, was.value, there).filter((field) => isTouched(field) && !isSame(valueIn(there, field), valueIn(was.value, field))).map((field) => ({ field, there: valueIn(there, field) }))
  })
  /** Have what there is in the place of what is typed there, or go on with that. */
  function settle(field: string, takes: boolean): void {
    const there = valueIn(begins(), field)
    const next = copy(was.value)
    setIn(next, field, there)
    if (takes) setIn(now, field, there)
    was.value = next
  }

  const forget = () => { put(null) }
  function startOver(): void {
    forget()
    sending.toFirst()
  }
  const asides = computed(() => at().aside as Kept<T>[])
  /** Have the one that was refused in the form, and what is typed there in its place. */
  function takeUp(one: Kept<T>): void {
    const mine = isTyped.value ? shown({ now: copy(now), was: was.value, why: refused.value, hid: false }) : null
    set(key, { ...at(), aside: at().aside.flatMap((other) => (other === one ? mine ? [mine] : [] : [other])) })
    put(one)
    sending.toFirst()
  }
  const throwAway = (one: Kept<T>): void => set(key, { ...at(), aside: at().aside.filter((other) => other !== one) })

  // -- opened, and left
  const mine: Open = { isFree: () => !isTyped.value && !going.value, put: (one) => { put(one as Kept<T>) } }
  open.set(key, [...open.get(key) ?? [], mine])
  const stored = store?.now() ?? {}
  if (store && Object.keys(stored).length) put({ now: { ...begins(), ...stored }, was: begins(), why: null, hid: hidden().length > 0 })
  if (store) {
    watch(now, () => {
      isOver = false
      if (isTyped.value) store.keep(shown({ now: copy(now), was: was.value, why: null, hid: false })?.now ?? copy(was.value))
      else store.drop()
    }, { deep: true })
  }
  const { kept, aside } = isBack.value ? NOTHING : at()
  const [last, ...others] = kept ? [kept, ...aside] : aside
  if (last) {
    set(key, { kept: null, aside: others }) // it is in one place at a time: here, until this is left
    put(last as Kept<T>)
  }
  if (!store) watch(isTyped, (is) => { typedNow[is ? 'add' : 'delete'](mine) }, { immediate: true, flush: 'sync' })
  onMounted(() => { if (last) sending.toFirst() })
  onBeforeUnmount(() => {
    open.set(key, (open.get(key) ?? []).filter((one) => one !== mine))
    typedNow.delete(mine)
    const isOn = going.value && !isSame(now, sent?.now)
    if (!isTyped.value || isOver || store?.isDraft || (going.value && !isOn)) return // one that is on its way is back here when it is refused
    const hid = hidden().some(isTouched)
    const one = shown({ now: copy(now), was: isOn && sent ? sent.now : was.value, why: refused.value, hid })
    if (!one) return tell(`What you typed hidden for ${name} is not kept.`)
    const there = at()
    if (!store) set(key, there.kept ? { ...there, aside: [...there.aside, one] } : { ...there, kept: one }) // it was open twice
    const act = { label: 'Discard', run: () => { if (store) store.drop(); else set(key, { kept: at().kept === one ? null : at().kept, aside: at().aside.filter((other) => other !== one) }) } }
    if (!notice.value?.failed) tell(`What you typed for ${name} is kept, and not saved. Open it again to go on.`, { act })
  })
  return proxyRefs({ now, was, turn, isTyped, isBack, lacks, newer, settle, forget, startOver, asides, takeUp, throwAway, ...sending })
}
/** How a form is sent whose draft the server keeps, of the one `form` that a level has: `text` is what is
 * typed (null: nothing) and `type` has it say something else. */
export function useDrafted<T extends object>({ level, form, text, type, typesOn, close, first }: Pick<FormOf<T>, 'level' | 'form' | 'typesOn' | 'close' | 'first'> & { text: () => T | null; type: (text: T | null) => void }) {
  const key = JSON.stringify([level, form])
  const at = () => places.get(key) ?? NOTHING
  const asides = computed(() => at().aside as Kept<T>[])
  const sending = useSending<T | null>({
    typed: () => copy(text()), typesOn, first,
    empty: () => type(null),
    back(sent, why) {
      if (!sent) return 'gone'
      const one: Kept<T> = { now: sent, was: {} as T, why, hid: false }
      const its = open.get(key)?.at(-1)
      if (its?.isFree()) its.put(one)
      else if (text()) set(key, { ...at(), aside: [...at().aside, one] }) // the next one is the draft by now
      else type(sent)
      return its?.isFree() ? 'here' : 'kept'
    },
    done() {
      const [next] = asides.value
      if (next) takeUp(next)
      else close()
      return !next
    },
  })
  const mine: Open = { isFree: () => !text() && !sending.going.value, put(one) {
    type(one.now as T)
    sending.refused.value = one.why
  } }
  open.set(key, [...open.get(key) ?? [], mine])
  onBeforeUnmount(() => { open.set(key, (open.get(key) ?? []).filter((one) => one !== mine)) })
  function takeUp(one: Kept<T>): void {
    const now = copy(text())
    set(key, { ...at(), aside: at().aside.flatMap((other) => (other !== one ? [other] : now ? [{ now, was: {}, why: sending.refused.value, hid: false }] : [])) })
    mine.put(one)
    sending.toFirst()
  }
  const throwAway = (one: Kept<T>): void => set(key, { ...at(), aside: at().aside.filter((other) => other !== one) })
  return proxyRefs({ ...sending, asides, takeUp, throwAway })
}
/** How a sentence calls the form that says `title`. */
export const calledBy = (title: string): string => (/^New\b/.test(title) ? `a ${title.charAt(0).toLowerCase()}${title.slice(1)}` : `“${title}”`)

/** For a test: a page that starts anew has none. */
export function forgetForms(): void {
  places.clear()
  open.clear()
  typedNow.clear()
}
