// What keeps SQL that is typed and not saved: the draft of a query, or of the new one, for this
// page and for the next one after a reload, a crash or a restart. It outlives the page of its query:
// a text that is not kept yet is sent until it is, wherever the reader went.
//
// It has one request on its way at a time, and each says who types (`writer`: new for every keeper,
// and only in this page's memory, so a copied tab is another one), in which order (`number`), and
// which edit of the draft it was made from (`base`). So `query` can tell a text that comes late from
// a newer one, and never puts one page's in place of another's (plugins/query/README.md). When
// another was typed meanwhile, both are kept, and the reader says which goes on.
//
// No storage of the browser, no address and no tab's name holds a word of it.
import { shallowReactive } from 'vue'
import { Failure, failureOf, get, inLevel, type Issue, post, warningsIn } from '../../api'
import { failing } from '../../poll'
import { atClose, bytesOf, type Closing, inTime, isNotRun, pauseAfter } from '../../sending'
import { changedSince } from '../../undos'
import { type Drafted, ENGINES, type LeftOut, type Typed } from './shapes'

const PAUSE = 2000 // ms after the last letter
const LONGEST = 15_000 // while the typing goes on

const AHEAD = 'a save or a discard goes first' // why a draft on its way is waited for no more

/** What the same text would be told again. All else may end without it: a tenant is unarchived in a
 * terminal, say. A draft makes no run, so a try costs nothing. */
const SAME_AGAIN = new Set(['SECRET_IN_TEXT', 'QUERY_TOO_LARGE', 'BODY_TOO_LARGE', 'INVALID_PARAMS', 'INVALID_REQUEST'])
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

/** The edited text of a query. */
export interface Edit {
  sql: string
  /** The query's latest revision when the edit began: a save says that it is made from it. */
  after: number
  /** The revision whose text it began as. */
  rev: number
}
/** The text of a level's Scratch page: no save takes it away. */
export interface ScratchText { sql: string }
/** A query that is not there yet, as its form has it. */
export interface NewText {
  sql: string
  name: string
  engine: string
  description: string
}
/** Which text a save has, as the server's drafts know it. */
export interface Writing { base: number; writer: string; number: number }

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
export interface Keeper<T> extends Closing {
  readonly level: string
  readonly state: State<T>
  /** The reader typed `text`. `isSaved`: it is what is saved, or nothing at all, so no draft. */
  typed: (text: T, isSaved?: boolean) => void
  /** What the server says the draft is: it shows when it is newer and nothing here waits. The text
   * that it took the place of, to be told. */
  seen: (now: Typed) => T | undefined
  /** Do the save `work` in the draft's turn, telling it which text it saves. `then` hears at once
   * that it was saved, and what was typed since, and says which draft that is. */
  saving: <Done>(work: (writing: Writing) => Promise<Done>, then: (done: Done, since: T | null) => T | null) => Promise<Done>
  /** Throw it away: what it was. A text of elsewhere that is newer stays, and shows. */
  discard: () => Promise<T | null>
  /** For an Undo: refuse when it is not `now` any more, as it was edited again since. */
  still: (now: T | null) => void
  /** The same, and have `text` as the draft again. */
  back: (text: T, now: T | null) => Promise<void>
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

/** What was typed for a query whose name another one has now. */
export interface Left { id: string; name: string; engine: string; keeper: Keeper<Edit> }

const wordsOf = (text: object) => JSON.stringify({ ...text, after: 0, rev: 0 }) // which revision it was made from is no word of it
/** Whether the two say the same, whatever revision they were made from. */
const isSame = (a: object | null, b: object | null) => a === b || (!!a && !!b && wordsOf(a) === wordsOf(b))

/** The draft has the text, but for what this says of it. */
class KeptPartly extends Failure {}

/** What the draft has of `text`, when it does not have `out`. */
function without<T extends { sql: string }>(text: T, { lines, texts }: LeftOut): T {
  const sql = text.sql.split('\n').filter((_, i) => !lines.includes(i + 1)).join('\n')
  return { ...text, sql, ...Object.fromEntries(texts.map((name) => [name, ''])) }
}

function keepTyped<T extends { sql: string }>(level: string, of: string, read: (typed: Typed) => T | null): Keeper<T> {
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

  const at = (what: string) => inLevel(level, 'queries', of, what)
  const isChanged = () => typedNo !== keptNo
  const nextNumber = (base = known.edit): Writing => ({ base, writer, number: (number += 1) })

  function asked<Answer>(ask: (signal: AbortSignal) => Promise<Answer>, stop = new AbortController()): Promise<Answer> {
    return inTime(ask, (failure) => { Object.assign(state, { phase: 'failing', failure }) }, stop)
  }
  /** Have the draft be `its`. */
  async function take(its: T) {
    for (let i = 0; i < 3; i += 1) {
      const body = { ...its, ...nextNumber() }
      try {
        const said = await asked((signal) => post<Drafted>(at('draft'), body, { signal }), sending ??= new AbortController())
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
  const draftNow = async () => (await asked((signal) => get<{ typed: Typed }>(at('typed'), {}, signal))).typed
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
    if (!isChanged() || !last) return
    const [its, no] = [last, (sentNo = typedNo)]
    toldNo = -1
    if (state.phase !== 'failing') state.phase = 'sending'
    const mine = (sending = new AbortController())
    try {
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

  /** Nothing is on its way: say how things stand, and when the text is due. */
  function rest() {
    clearTimeout(timer)
    failing.delete(me)
    if (state.other) state.phase = 'apart'
    else if (!isChanged()) Object.assign(state, { phase: 'kept', failure: null, stuck: false })
    else {
      if (state.phase !== 'failing') state.phase = 'typing'
      const due = Math.min(typedAt + PAUSE, changedAt + LONGEST) - Date.now()
      if (!state.stuck) timer = window.setTimeout(() => void send().catch(() => {}), Math.max(tries ? pauseAfter(tries) : pages ? due : 0, 0))
    }
    atClose(me, isChanged() || !!state.other)
    const why = state.other ? ELSEWHERE : state.failure
    const what = state.isPartly && !state.other ? `not all you typed for ${name} is kept` : `what you typed for ${name} is not kept`
    if (!pages && why) failing.set(me, { failure: new Failure({ code: why.code, message: `${what}: ${why.message}`, hint: why.hint }), now: me.again })
  }

  const me: Keeper<T> = {
    level,
    state,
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
      if (now.of !== of || turns) return undefined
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
        const done = await work(nextNumber())
        knows(null, known.edit, null) // the save dropped it
        last = then(done, typedNo === no ? null : last)
        state.text = last
        settles(last ? no : typedNo)
        return done
      })
    },
    discard() {
      const [had, no] = [state.text, typedNo]
      return ahead(async () => {
        if (state.other) knows(state.other.text, otherEdit, state.other.at)
        else if (known.text || unsure) {
          try {
            const said = await asked((signal) => post<Drafted>(at('draft'), { discard: true, ...nextNumber() }, { signal }))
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
      throw new Failure({ code: 'EDITED_SINCE', message: `an edit of ${name} that began since is not saved`, hint: 'Discard that edit first, or go on with it.' })
    },
    async back(text, now) {
      me.still(now)
      me.typed(text)
      await send()
    },
    async reopen(text) {
      const now = state.text ? null : await inTurn(draftNow).catch(() => null)
      if (now) me.seen(now)
      if (state.text) return false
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
      state.other = null
      settles(typedNo)
      rest()
    },
    hurry() {
      if (isChanged() && !turns && state.phase === 'typing') void send().catch(() => {})
    },
    leftAt: () => at('left'),
    closing(room) {
      if (!isChanged() && !state.other) return { body: null, safe: true }
      if (state.other || state.stuck || !last || last.sql.length > room) return { body: null, safe: false }
      const body = { ...last, base: known.edit, writer, number: number + 1 }
      return bytesOf(body) <= room ? { body, safe: state.phase !== 'failing' } : { body: null, safe: false }
    },
    closed() {
      number += 1
      toldNo = typedNo
      unsure = true
    },
    told: () => toldNo === typedNo,
  }
  return me
}

export const NEW = 'new' // what the server calls the query that is not there yet
export const SCRATCH = 'scratch' // and the text of a level's Scratch page

/** All there are, by level and by the query's id, which a rename leaves as it is. */
const edits = shallowReactive(new Map<string, Keeper<Edit>>())
const news = shallowReactive(new Map<string, Keeper<NewText>>())
const scratches = shallowReactive(new Map<string, Keeper<ScratchText>>())
const keyOf = (level: string, of: string) => `${level} ${of}`

/** The one of a query, by its id. */
export function editOf(level: string, id: string): Keeper<Edit> {
  const found = edits.get(keyOf(level, id)) ?? keepTyped<Edit>(level, id, ({ sql, after, rev }) =>
    (sql === null ? null : { sql, after: after ?? 0, rev: rev ?? after ?? 0 }))
  edits.set(keyOf(level, id), found)
  return found
}
/** The one of a level's new query. */
export function newOf(level: string): Keeper<NewText> {
  const found = news.get(level) ?? keepTyped<NewText>(level, NEW, ({ sql, name, engine, description }) =>
    (sql === null ? null : { sql, name: name ?? '', engine: engine ?? ENGINES[0], description: description ?? '' }))
  news.set(level, found)
  return found
}
/** The one of a level's Scratch page. */
export function scratchOf(level: string): Keeper<ScratchText> {
  const found = scratches.get(level) ?? keepTyped<ScratchText>(level, SCRATCH, ({ sql }) => (sql === null ? null : { sql }))
  scratches.set(level, found)
  return found
}
/** What is typed and not saved, as far as this page knows; undefined when it does not. */
export const typedOf = (level: string, id: string): Edit | null | undefined => edits.get(keyOf(level, id))?.state.text
export const typedNew = (level: string): NewText | null | undefined => news.get(level)?.state.text

/** For the Undo of a first save, which archives the query: refuse while an edit of it waits here, as
 * the console does for one that it has. */
export function refuseTyped(level: string, id: string): void {
  if (typedOf(level, id)) throw changedSince('an edit of it was typed since, and is not saved')
}

/** For a test: a page that starts anew has none. */
export function forgetKeepers(): void {
  for (const one of [...edits.values(), ...news.values(), ...scratches.values()]) one.drop()
  for (const kind of [edits, news, scratches]) kind.clear()
}
