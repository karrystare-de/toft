// What keeps a text that is typed and not saved: its draft on the server, for this page and for the
// next one after a reload, a crash or a restart. It outlives the page it is typed in: a text that is
// not kept yet is sent until it is, wherever the reader went. A query's is one
// (`screens/queries/keeper.ts`), and what is typed for a task, an initiative, a description or a
// note (`drafts.ts`). A document has its own (`screens/documents/keeper.ts`), as it sends the pieces
// that changed, and has versions.
//
// It has one request on its way at a time, and each says who types (`writer`: new for every keeper,
// and only in this page's memory, so a copied tab is another one), in which order (`number`), and
// which edit of the draft it was made from (`base`). So the server can tell a text that comes late
// from a newer one, and never puts one page's in place of another's (`toft.dispatch.writing`). When
// another was typed meanwhile, both are kept, and the reader says which goes on.
//
// No storage of the browser, no address and no tab's name holds a word of it.
import { shallowReactive } from 'vue'
import { Failure, failureOf, get, inLevel, type Issue, post, warningsIn } from './api'
import { awayFrom, whyIn } from './notices'
import { failing } from './poll'
import { atClose, bytesOf, type Closing, inTime, isNotRun, pauseAfter } from './sending'

const PAUSE = 2000 // ms after the last letter

const AHEAD = 'a save or a discard goes first' // why a draft on its way is waited for no more

/** What the same text would be told again. All else may end without it: a tenant is unarchived in a
 * terminal, say. A draft makes no run, so a try costs nothing. */
const SAME_AGAIN = new Set(['SECRET_IN_TEXT', 'QUERY_TOO_LARGE', 'BODY_TOO_LARGE', 'INVALID_PARAMS', 'INVALID_REQUEST', 'ARTIFACT_NOT_FOUND'])
const NOT_KEPT: Issue = {
  code: 'TEXT_NOT_KEPT',
  message: 'the draft did not take this text',
  hint: 'Copy it, and reload the page.',
}
const ELSEWHERE: Issue = {
  code: 'TYPED_ELSEWHERE',
  message: 'another text was typed elsewhere meanwhile',
  hint: 'Both are here: choose which one goes on.',
}

/** What the server says the draft is. */
export interface Now {
  edit: number; typed_at: string | null
  /** Who wrote it last, and in which order; and whether it is no draft as the run that saves it did. */
  writer?: string | null; number?: number | null; is_saved?: boolean
}
/** What it says of a text that was sent, or thrown away. */
export interface Told<Out> extends Now { kept: boolean; draft: boolean; left_out: Out | null }
/** A place where a text is typed. */
export interface Place<T, Its extends Now, Out> {
  level: string
  /** Where its routes are in the level: what is `typed`, its `draft`, and what a closing page `left`. */
  path: readonly string[]
  /** Whether that is of this place. */
  isIts: (now: Its) => boolean
  /** Its text; null when it has none. */
  read: (now: Its) => T | null
  /** What the draft has of `text`, when it does not have `out`. */
  without: (text: T, out: Out) => T
  /** What the text says, apart from what it was made from. */
  words: (text: T) => string
  /** The text as its writer copies it. */
  plain: (text: T) => string
  /** ms from the first letter until it is sent, while the typing goes on. */
  longest: number
  /** What is sent to throw the draft away. */
  none: object
}

/** Which text a save has, as the server's drafts know it. */
export interface Writing { base: number; writer: string; number: number }

/** A save of what is typed, which the console ends: it drops the draft itself once that is saved, as
 * the page may be closed by then. */
export interface Save<T> {
  /** Which draft that is, to go with the save; and what it says. */
  draft: Writing
  text: T
  /** It ended: whether it was saved, or null when nobody said so, which the console is asked for until
   * it says. What was typed since stays. Whether it was saved. */
  over: (isWell: boolean | null) => Promise<boolean>
}

export interface State<T> {
  /** What is typed and not saved; null when nothing is. */
  text: T | null
  /** `typing`: some of it is not sent yet. `apart`: another text was typed elsewhere meanwhile. */
  phase: 'kept' | 'typing' | 'sending' | 'failing' | 'apart'
  /** Why it is not kept. */
  failure: Failure | null
  /** Whether it is sent again only once it is another text: this one would be refused again. */
  stuck: boolean
  /** Whether the draft has the rest of it, without what holds a password. */
  isPartly: boolean
  /** When the draft last took a text, from here or elsewhere; null when it has none. */
  keptAt: string | null
  /** The text that was typed elsewhere, and when. */
  other: { text: T; at: string | null } | null
}
export interface Keeper<T, Its = never> extends Closing {
  readonly level: string
  readonly state: State<T>
  /** The text as its writer copies it; nothing when none is typed. */
  plain: () => string
  /** The reader typed `text`. `isSaved`: it is what is saved, or nothing at all, so no draft. */
  typed: (text: T, isSaved?: boolean) => void
  /** What the server says the draft is: it shows when it is newer and nothing here waits. The text
   * that it took the place of, to be told. */
  seen: (now: Its) => T | undefined
  /** Do the save `work` in the draft's turn, telling it which text it saves. `then` hears at once
   * that it was saved, and what was typed since, and says which draft that is. */
  saving: <Done>(work: (writing: Writing) => Promise<Done>, then: (done: Done, since: T | null) => T | null) => Promise<Done>
  /** What is typed is about to be saved, by a call that says so to the console: nothing more of that
   * text is sent until it is over. Null when nothing is typed. */
  saves: () => Save<T> | null
  /** Throw it away: what it was. A text of elsewhere that is newer stays, and shows. */
  discard: () => Promise<T | null>
  /** For an Undo: refuse when it is not `now` any more, as it was edited again since. */
  still: (now: T | null) => void
  /** The same, and have `text` as the draft again. */
  back: (text: T, now: T | null) => Promise<void>
  /** Before a save is taken back: refuse when something else is typed by now, here or elsewhere, as the
   * text that was saved could be no draft then. */
  free: () => Promise<void>
  /** A save was taken back: have the `text` it saved as the draft again. False when something was
   * typed since, here or elsewhere: that is what the draft is. */
  reopen: (text: T) => Promise<boolean>
  /** Of two that were typed at once, go on with this one, or the other: the one that goes. */
  takeMine: () => Promise<T | null>
  takeOther: () => Promise<T | null>
  /** A page shows it, and how it calls it: `orders`. */
  shows: (name: string) => void
  /** That page is left. */
  leave: () => void
  /** Let the text go, unsent. */
  drop: () => void
}

/** The draft has the text, but for what this says of it. */
class KeptPartly extends Failure {}

export function keepTyped<T extends object, Its extends Now, Out>({ level, path, isIts, read, without, words, plain, longest, none }: Place<T, Its, Out>): Keeper<T, Its> {
  const isSame = (a: T | null, b: T | null) => a === b || (!!a && !!b && words(a) === words(b))
  const writer = crypto.randomUUID()
  const state = shallowReactive<State<T>>({ text: null, phase: 'kept', failure: null, stuck: false, isPartly: false, keptAt: null, other: null })
  let last: T | null = null // what was typed last, also when that is what is saved
  let known: { text: T | null; edit: number } = { text: null, edit: 0 } // the draft, when the server last said so
  let unsure = false // whether something was sent since, with no word on whether it came
  let otherEdit = 0
  let number = 0
  // Each change of the text here has a number. Only an answer that says a text is kept makes its
  // number the last one kept.
  let typedNo = 0
  let sentNo = 0
  let keptNo = 0
  /** The text that a save has, and the number it has from a closing page: lower than the save's, so it
   * brings nothing back that is saved. `ask`: nobody said how the save ended, and this wants to know. */
  let held: { no: number; left: number; ask?: (isWell: boolean) => void } | null = null
  let toldNo = -1 // of the text the closing page sent, until this sends again
  let changedAt = 0 // when the first letter came that is not sent yet
  let typedAt = 0
  let pages = 0 // that show it
  let name = ''
  let tries = 0
  let turns = 0 // that are being done, or wait for one that is
  let queue: Promise<unknown> = Promise.resolve()
  let sending: AbortController | null = null // a draft that is on its way
  let timer: number | undefined

  const at = (what: string) => inLevel(level, ...path, what)
  const isChanged = () => typedNo !== keptNo
  const isHeld = () => held?.no === typedNo
  const nextNumber = (base = known.edit): Writing => ({ base, writer, number: (number += 1) })

  function asked<Answer>(ask: (signal: AbortSignal) => Promise<Answer>, stop = new AbortController()): Promise<Answer> {
    return inTime(ask, (failure) => { Object.assign(state, { phase: 'failing', failure }) }, stop)
  }
  /** Have the draft be `its`. */
  async function take(its: T) {
    for (let i = 0; i < 3; i += 1) {
      const body = { ...its, ...nextNumber() }
      try {
        const said = await asked((signal) => post<Told<Out>>(at('draft'), body, { signal }), sending ??= new AbortController())
        if (said.kept) {
          const { left_out: out } = said
          knows(said.draft ? (out ? without(its, out) : its) : null, said.edit, said.typed_at)
          if (out) throw new KeptPartly(warningsIn(said)[0] ?? NOT_KEPT)
          return
        }
      } catch (error) {
        if ((error as Failure).code !== 'DRAFT_STALE') throw error
      }
      if (await catchUp(its)) return
    }
    throw new Failure(NOT_KEPT)
  }
  /** Another text came before `its`. When it is only the one this was made from, or this one itself,
   * this goes on from it. Else the reader chooses; but one who typed all back to what is saved has
   * no text to choose, and gets the other one: true. */
  async function catchUp(its: T): Promise<boolean> {
    const now = await draftNow()
    const theirs = read(now)
    if (theirs && ![known.text, its].some((one) => isSame(one, theirs))) {
      if (!state.text) {
        knows(theirs, now.edit, now.typed_at)
        last = state.text = theirs
        return true
      }
      state.other = { text: theirs, at: now.typed_at }
      otherEdit = now.edit
      throw new Failure(ELSEWHERE)
    }
    knows(theirs, now.edit, now.typed_at)
    return false
  }
  const draftNow = async () => (await asked((signal) => get<{ typed: Its }>(at('typed'), {}, signal))).typed
  function knows(text: T | null, edit: number, keptAt: string | null) {
    known = { text, edit }
    unsure = false
    state.keptAt = keptAt
  }
  /** All that was typed up to `no` is kept, or gone. */
  function settles(no: number) {
    keptNo = no
    tries = 0
    Object.assign(state, { phase: 'kept', failure: null, stuck: false, isPartly: false, other: null })
  }
  /** The text here is `text` from now on, and nothing of it waits. */
  function becomes(text: T | null) {
    last = state.text = text
    settles(typedNo)
  }

  /** What is typed goes with a save from now on: which draft that is. */
  function hold(): Writing {
    held = { no: typedNo, left: (number += 1) }
    return nextNumber()
  }
  /** What a save had is saved, and the console dropped its draft. */
  function isGone(no: number, its: T): void {
    if (typedNo !== no) {
      if (isSame(state.text, its)) void me.discard().catch(() => {}) // typed again, or typed back
      return
    }
    const { text, at: keptAt } = state.other ?? { text: null, at: null }
    knows(text, state.other ? otherEdit : known.edit, keptAt)
    becomes(text)
    if (!turns) rest()
  }

  /** Do `work` after what is being done, so no older text can come after a newer one. */
  function inTurn<Done>(work: () => Promise<Done>): Promise<Done> {
    clearTimeout(timer)
    turns += 1
    const turn = queue.then(work).finally(() => {
      turns -= 1
      if (!turns) rest()
    })
    queue = turn.catch(() => {})
    return turn
  }
  /** The same, with no wait for a draft on its way: its number is lower, so it can't come after. */
  function ahead<Done>(work: () => Promise<Done>): Promise<Done> {
    const turn = inTurn(work)
    sending?.abort(AHEAD)
    return turn
  }
  const send = () => inTurn(async () => {
    if (state.other) throw new Failure(ELSEWHERE)
    if (!held?.ask && (!isChanged() || !last || isHeld())) return
    toldNo = -1
    if (state.phase !== 'failing') state.phase = 'sending'
    const mine = (sending = new AbortController())
    try {
      const { ask, left = 0 } = held ?? {}
      if (ask) {
        const now = await draftNow()
        const isWell = !read(now) && now.writer === writer && (!!now.is_saved || (now.number ?? 0) > left + 1)
        held = null
        ask(isWell)
        if (isWell || !isChanged()) return
      }
      const [its, no] = [last as T, (sentNo = typedNo)]
      await take(its)
      settles(no)
    } catch (error) {
      const failure = failureOf(error)
      unsure ||= isNotRun(failure)
      if (state.other) Object.assign(state, { phase: 'apart', failure: null, stuck: false })
      else if (mine.signal.reason === AHEAD) state.phase = 'typing'
      else {
        Object.assign(state, { phase: 'failing', failure, stuck: SAME_AGAIN.has(failure.code), isPartly: failure instanceof KeptPartly })
        tries += 1
      }
      throw failure
    } finally {
      sending = null
    }
  })

  /** The text of here goes, as its writer has no use for it: what the draft has stays. */
  function letGo(): () => Promise<void> {
    const had = state.text
    becomes(known.text)
    if (!turns) rest()
    return async () => { if (had) await me.back(had, known.text).catch(() => {}) } // it is said why it is not kept
  }
  /** Nothing is on its way: say how things stand, and when the text is due. */
  function rest() {
    clearTimeout(timer)
    failing.delete(me)
    if (state.other) state.phase = 'apart'
    else if (!isChanged() && !held?.ask) Object.assign(state, { phase: 'kept', failure: null, stuck: false })
    else {
      if (state.phase !== 'failing') state.phase = 'typing'
      const due = held?.ask ? 0 : Math.min(typedAt + PAUSE, changedAt + longest) - Date.now()
      if (!state.stuck && (held?.ask || !isHeld())) timer = window.setTimeout(() => void send().catch(() => {}), Math.max(tries ? pauseAfter(tries) : pages ? due : 0, 0))
    }
    atClose(me, isChanged() || !!state.other)
    const why = state.other ? ELSEWHERE : state.failure
    const what = state.isPartly && !state.other ? `not all you typed for ${name} is kept` : `what you typed for ${name} is not kept`
    if (pages || !why) return
    const { text } = state
    const failure = new Failure({ code: why.code, message: `${what}: ${why.message}`, hint: why.hint, level })
    const on = awayFrom(level, state.isPartly && !state.other ? 'not all that was typed is kept.' : 'what was typed is not kept.', whyIn(level))
    failing.set(me, { failure, on, now: me.again, typed: text ? { level, name, text: () => plain(text), letGo } : undefined })
  }

  const me: Keeper<T, Its> = {
    level,
    state,
    plain: () => (state.text ? plain(state.text) : ''),
    typed(text, isSaved = false) {
      typedAt = Date.now()
      if (typedNo === sentNo || !isChanged()) changedAt = typedAt
      typedNo += 1
      last = text
      state.text = isSaved ? null : text
      if (state.stuck) {
        state.stuck = false
        tries = 0
      }
      if (!turns) rest()
      else atClose(me, true)
    },
    seen(now) {
      if (!isIts(now) || turns || held) return undefined
      const theirs = read(now)
      if (state.other) {
        if (now.edit <= otherEdit) return undefined
        otherEdit = now.edit
        state.other = theirs && !isSame(theirs, last) ? { text: theirs, at: now.typed_at } : null
        if (!state.other) {
          knows(theirs, now.edit, now.typed_at)
          rest()
        }
        return undefined
      }
      if (now.edit <= known.edit || isChanged()) return undefined
      knows(theirs, now.edit, now.typed_at)
      const had = state.text
      becomes(theirs)
      return had && !isSame(had, theirs) ? had : undefined
    },
    saving(work, then) {
      const no = typedNo // now: what is typed while it waits for its turn is not what it saves
      return ahead(async () => {
        toldNo = -1
        const done = await work(hold()).finally(() => { held = null })
        knows(null, known.edit, null) // the save dropped it
        last = then(done, typedNo === no ? null : last)
        state.text = last
        settles(last ? no : typedNo)
        return done
      })
    },
    saves() {
      const [its, no] = [state.text, typedNo]
      if (!its) return null
      const draft = hold()
      number += 1 // the console's, as it drops the draft
      unsure = true
      sending?.abort(AHEAD)
      if (!turns) rest()
      return {
        draft,
        text: its,
        async over(isWell) {
          if (isWell === null && held?.no === no) {
            return new Promise<boolean>((said) => {
              const ask = (known: boolean) => {
                if (known) isGone(no, its)
                said(known)
              }
              held = { no, left: draft.number - 1, ask }
              void send().catch(() => {})
            })
          }
          if (held?.no === no) held = null
          if (isWell) isGone(no, its)
          else if (isChanged()) void send().catch(() => {})
          return !!isWell
        },
      }
    },
    discard() {
      const [had, no] = [state.text, typedNo]
      return ahead(async () => {
        if (state.other) knows(state.other.text, otherEdit, state.other.at)
        else if (known.text || unsure) {
          try {
            const said = await asked((signal) => post<Told<Out>>(at('draft'), { ...none, ...nextNumber() }, { signal }))
            knows(null, said.edit, null)
          } catch (error) {
            if ((error as Failure).code !== 'DRAFT_STALE') throw error
            const now = await draftNow()
            knows(read(now), now.edit, now.typed_at)
          }
        }
        if (typedNo === no) becomes(known.text)
        return had
      })
    },
    still(now) {
      if (isSame(state.text, now)) return
      throw new Failure({ code: 'EDITED_SINCE', message: `an edit of ${name} that began since is not saved`, hint: 'Discard that edit first, or go on with it.', level })
    },
    async back(text, now) {
      me.still(now)
      me.typed(text)
      await send()
    },
    async free() {
      const now = state.text ? null : await inTurn(draftNow).catch(() => null)
      if (now) me.seen(now)
      if (!state.text) return
      throw new Failure({
        code: 'TYPED_SINCE', message: `something else is typed for ${name} by now, so the text that was saved would be kept nowhere`,
        hint: 'Copy it first, or save or discard what is typed.', level,
      })
    },
    async reopen(text) {
      try {
        await me.free()
      } catch {
        return false
      }
      await me.back(text, null).catch(() => {}) // its page says why it is not kept
      return true
    },
    async takeMine() {
      const gone = state.other
      if (!gone) return null
      known = { text: gone.text, edit: otherEdit }
      state.other = null
      state.phase = 'typing'
      await send()
      return gone.text
    },
    async takeOther() {
      const had = state.text
      if (!state.other) return null
      knows(state.other.text, otherEdit, state.other.at)
      becomes(state.other.text)
      if (!turns) rest()
      return had
    },
    async again() {
      state.stuck = false
      await send()
    },
    shows(called) {
      name = called
      pages += 1
      failing.delete(me)
    },
    leave() {
      pages -= 1
      me.hurry()
      if (!turns) rest()
    },
    drop() {
      held = null
      state.other = null
      settles(typedNo)
      rest()
    },
    hurry() {
      if (isChanged() && !turns && state.phase === 'typing') void send().catch(() => {})
    },
    goOn() {
      if (state.failure && isNotRun(state.failure) && !state.stuck && !turns) void send().catch(() => {})
    },
    leftAt: () => at('left'),
    closing(room) {
      if (!isChanged() && !state.other) return { body: null, safe: true }
      if (state.other || state.stuck || !last) return { body: null, safe: false }
      const body = { ...last, base: known.edit, writer, number: held && isHeld() ? held.left : number + 1 }
      return bytesOf(body) <= room ? { body, safe: state.phase !== 'failing' } : { body: null, safe: false }
    },
    closed() {
      number += 1
      toldNo = typedNo
      unsure = true
    },
    told: () => toldNo === typedNo,
    waits: isChanged,
    fails: () => state.phase === 'failing' || state.phase === 'apart',
  }
  return me
}
