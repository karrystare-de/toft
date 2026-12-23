// What keeps the text of a document while it is written. It outlives the page of the document: a
// text that is not kept yet is sent until it is, wherever the reader went.
//
// It has one request on its way at a time, and each says who writes (`writer`: new for every
// keeper, and only in this page's memory, so a copied tab is another one), in which order
// (`number`), and which text it was made from (`base`). So `docs` can tell a text that comes late
// from a newer one, and never puts one page's in place of another's (plugins/docs/README.md).
//
// Nothing here puts a text in the editor in place of one that is not kept: when another was
// written meanwhile, this one becomes a version of its own, and the writer says which goes on.
import { shallowReactive } from 'vue'
import { Failure, failureOf, get, inLevel, type Issue, post } from '../../api'
import { tellFailure } from '../../notices'
import { failing } from '../../poll'
import { type Piece, pieceOf } from './piece'
import type { Aside, Document, Drafted, Saved } from './shapes'

const DRAFT_AFTER = 2000 // ms after the first letter that is not sent yet
const PACE = 10 // a draft that takes a second is sent every ten: at most a tenth of the time
const SLOWEST = 15_000
const RESTS = [1000, 2000, 4000, 8000, 15_000] // between the tries of one that fails
const LONG = 10_000 // without an answer: the page says so
const GIVEN_UP = 60_000 // more than the console waits for a busy level
const AT_CLOSE = 60_000 // bytes: a browser lets 64 KiB outlive its page

/** What the next try would be told again, with the same text. */
const SAME_AGAIN = new Set(['TEXT_TOO_LARGE', 'INVALID_PARAMS', 'INVALID_REQUEST', 'HOLDS_LINK'])
/** What says that nothing was run, or maybe not: it is asked for again. */
const NOT_RUN = new Set(['CONSOLE_STOPPED', 'CONSOLE_STOPPING', 'CONSOLE_BUSY', 'LEVEL_BUSY', 'CATALOG_BUSY', 'NOT_ANSWERED', 'UNREADABLE_ANSWER'])

const NOT_ANSWERED: Issue = {
  code: 'NOT_ANSWERED',
  message: 'the console takes long to answer',
  hint: 'Your text stays here and is sent again. If this stays, look at the terminal toft console runs in.',
}
const NOT_KEPT: Issue = {
  code: 'TEXT_NOT_KEPT',
  message: 'the document did not take this text',
  hint: 'Copy it, and reload the page.',
}
const ELSEWHERE: Issue = {
  code: 'WRITTEN_ELSEWHERE',
  message: 'the document was changed elsewhere meanwhile',
  hint: 'Both texts are kept as versions: compare them, and choose which one goes on.',
}

/** The editor, as far as its text goes. */
export interface Editing {
  text: () => string
  show: (text: string) => void
}
export interface State {
  /** `typing`: some of it is not sent yet. `apart`: another text was written meanwhile. */
  phase: 'kept' | 'typing' | 'sending' | 'failing' | 'apart'
  /** Why it is not kept; or, of one that is, why no version of it is. */
  failure: Failure | null
  /** Whether it is sent again only once it is another text: this one would be refused again. */
  stuck: boolean
  /** The versions that hold this text and the other one. */
  apart: Aside | null
  /** When the document last took a text from here. */
  keptAt: number | null
  /** The document's latest version, and whether its text is not in one yet. */
  latest: number
  draft: boolean
}
export interface Keeper {
  /** New for each: what tells its texts from another page's. */
  readonly writer: string
  readonly state: State
  readonly level: string
  readonly id: string
  /** The text, also while no page shows it. */
  text: () => string
  /** Which change of the text it knows (`edit`), to ask for a later one only. */
  edit: () => number
  attach: (editor: Editing) => void
  /** The writer changed the text. */
  typed: () => void
  /** What the document is now: its text is shown if it is a newer one, and nothing here waits.
   * True when it took the place of the one in the editor. */
  seen: (now: Document) => boolean
  /** Have all there is kept, in a version; it throws a `Failure` when that can't be. */
  flush: () => Promise<void>
  keepVersion: (name?: string) => Promise<Saved>
  /** Try again now. */
  again: () => Promise<void>
  /** Of two texts that were written at once, go on with this one, or the other. */
  takeMine: () => Promise<void>
  takeTheirs: () => Promise<void>
  /** The page is left: keep a version, and end once all is kept. */
  leave: () => void
  /** Let the text go. */
  drop: () => void
  /** Whether all it had is kept, or let go, after its page was left. */
  ended: () => boolean
  hurry: () => void
  /** What to send as the browser's page closes: null when nothing is to be kept; and whether all
   * of it would come through. */
  closing: (room: number) => { body: object | null; safe: boolean }
  /** `body` was sent, and nobody will say how that went. */
  closed: () => void
}

/** All there are: of a page that is open, or whose text is not kept yet. */
export const keepers = new Set<Keeper & { left: () => boolean }>()
/** The one a page left with a text that is not kept yet. */
export const findKeeper = (level: string, id: string): Keeper | undefined =>
  [...keepers].find((one) => one.left() && one.level === level && one.id === id)

const bytesOf = (body: object) => new TextEncoder().encode(JSON.stringify(body)).length

/** The browser's page closes (`beforeunload`: it can still ask to stay; `pagehide`: it goes). */
export function leaveAll(event: Event): void {
  let room = AT_CLOSE
  for (const keeper of keepers) {
    const { body, safe } = keeper.closing(room)
    if (event.type === 'beforeunload') {
      if (body) room -= bytesOf(body)
      if (safe) continue
      event.preventDefault()
      keeper.again().catch(() => {}) // while the browser asks
    } else if (body) {
      room -= bytesOf(body)
      post(inLevel(keeper.level, 'documents', keeper.id, 'left'), body, { keepalive: true }).catch(() => {})
      keeper.closed()
    }
  }
}
const hidden = () => { if (document.hidden) for (const keeper of keepers) keeper.hurry() }

function listen(on: boolean) {
  const change = on ? 'addEventListener' : 'removeEventListener'
  window[change]('beforeunload', leaveAll) // only while there is one: it keeps a page out of the browser's memory
  window[change]('pagehide', leaveAll)
  document[change]('visibilitychange', hidden)
}

interface Keeping {
  level: string
  document: Document
  /** Seconds without a change after which a version is kept. */
  versionAfter: () => number
}
export function keepText({ level, document: first, versionAfter }: Keeping): Keeper {
  const { id } = first
  const writer = crypto.randomUUID()
  const state = shallowReactive<State>({
    phase: 'kept', failure: null, stuck: false, apart: null, keptAt: null, latest: first.latest, draft: first.draft,
  })
  let { title } = first
  let editor: Editing | null = null
  let last = first.text ?? '' // the text, while no editor has it
  let known = { text: last, edit: first.edit } // what the document held when it last said so
  let maybe: string | null = null // what was sent since, with no word on whether it came
  let aside: string | null = null // the text that is a version of its own already
  let number = 0
  let changed = false // whether the text may be another than `known`
  let changedAt = 0 // when the first letter came that is not sent yet
  let typedAt = 0
  let owed = false // whether what was typed here is in no version yet
  let left = false
  let dropped = false
  let tries = 0
  let pace = DRAFT_AFTER
  let turns = 0 // that are being done, or wait for one that is
  let queue: Promise<unknown> = Promise.resolve()
  let timer: number | undefined

  const text = () => editor?.text() ?? last
  const at = (...path: string[]) => inLevel(level, 'documents', id, ...path)

  /** Ask the server: to do `what`, or with no `body` to say what the document is. */
  async function asked<T>(what: string, body?: object): Promise<T> {
    const stop = new AbortController()
    const long = window.setTimeout(() => {
      Object.assign(state, { phase: 'failing', failure: new Failure(NOT_ANSWERED) })
    }, LONG)
    const end = window.setTimeout(() => stop.abort(), GIVEN_UP)
    try {
      return await (body ? post<T>(at(what), body, { signal: stop.signal }) : get<T>(at(), {}, stop.signal))
    } catch (error) {
      throw stop.signal.aborted ? new Failure(NOT_ANSWERED) : failureOf(error)
    } finally {
      clearTimeout(long)
      clearTimeout(end)
    }
  }
  function knows(now: { edit: number; latest: number; draft?: boolean }, its: string) {
    known = { text: its, edit: now.edit }
    maybe = null
    Object.assign(state, { latest: now.latest, draft: now.draft ?? false })
  }

  /** Have the document take `its`, by the operation `what`. */
  async function take<T extends { kept: boolean; edit: number }>(what: string, its: string, more: object = {}): Promise<T> {
    for (let i = 0; i < 3; i += 1) {
      number += 1
      if (its !== known.text) maybe = its
      try {
        const said = await asked<T>(what, { ...more, text: its, base: known.edit, writer, number })
        if (said.kept) {
          state.keptAt = Date.now()
          return said
        }
      } catch (error) {
        if ((error as Failure).code !== 'DRAFT_STALE') throw error
      }
      await catchUp(its)
    }
    throw new Failure(NOT_KEPT)
  }
  /** Another text came before `its`. When it is only the one this was made from, written again,
   * or this one itself, this goes on from it. Else both are kept, and the writer chooses. */
  async function catchUp(its: string) {
    const now = await asked<Document>('')
    const theirs = now.text ?? ''
    if (![known.text, maybe, its].includes(theirs)) {
      await setAside(its)
      throw new Failure(ELSEWHERE)
    }
    knows(now, theirs)
  }
  async function setAside(its: string) {
    const apart = await asked<Aside>('aside', { text: its })
    Object.assign(state, { apart, latest: Math.max(apart.mine, apart.theirs), draft: false })
    aside = its
    tries = 0
  }

  /** Do `work` after what is being done, so no older text can come after a newer one. */
  function inTurn<T>(work: () => Promise<T>): Promise<T> {
    clearTimeout(timer)
    turns += 1
    const turn = queue.then(work).finally(() => {
      turns -= 1
      if (!turns) rest()
    })
    queue = turn.catch(() => {})
    return turn
  }

  /** Send the text there is now, and keep a version of it: when one is `owed`, or when `asked` for. */
  function send(version: 'none' | 'owed' | 'asked', name?: string): Promise<Saved | undefined> {
    const its = text()
    changed = false
    return inTurn(async () => {
      if (state.apart && !left) throw new Failure(ELSEWHERE)
      if (state.phase !== 'failing') state.phase = 'sending'
      try {
        const saved = state.apart ? await setAside(its) : await sent(its, version, name)
        Object.assign(state, { phase: 'kept', failure: null })
        tries = 0
        return saved ?? undefined
      } catch (error) {
        const failure = failureOf(error)
        const isDraft = its === known.text && maybe === null
        if (!isDraft) changed = true
        if (failure.code === ELSEWHERE.code) {
          state.failure = null
          changed = text() !== aside
        }
        else if (!isDraft || NOT_RUN.has(failure.code)) {
          Object.assign(state, { phase: 'failing', failure, stuck: SAME_AGAIN.has(failure.code) })
        } else {
          state.phase = 'kept'
          if (version === 'owed') { // each try would be a failed run
            owed = false
            state.failure = failure
            if (left) tellFailure({ ...named(failure, 'has no version of what was typed last, only a draft'), code: failure.code })
          }
        }
        throw failure
      }
    })
  }
  async function sent(its: string, version: 'none' | 'owed' | 'asked', name?: string): Promise<Saved | undefined> {
    if (its !== known.text || maybe !== null) {
      const began = performance.now()
      const said = await take<Drafted>('draft', its)
      knows(said, its)
      pace = Math.min(Math.max(DRAFT_AFTER, PACE * (performance.now() - began)), SLOWEST)
      owed = said.draft
    }
    if (version === 'none' || (version === 'owed' && !owed)) return undefined
    const saved = await take<Saved>('save', its, name ? { name } : {})
    knows({ edit: saved.edit, latest: saved.version }, its)
    owed = false
    return saved
  }

  /** Nothing is on its way: say how things stand, and when the next thing is due. */
  function rest() {
    clearTimeout(timer)
    if (dropped) return
    const after = (ms: number, version: 'none' | 'owed') => {
      timer = window.setTimeout(() => void send(version).catch(() => {}), Math.max(ms, 0))
    }
    failing.delete(me)
    if (state.apart && (!left || text() === aside)) {
      state.phase = 'apart'
      if (left) leaveApart(state.apart)
      else if (changed) timer = window.setTimeout(asideAgain, Math.max(tries ? pause() : changedAt + SLOWEST - Date.now(), 0))
    } else if (state.phase === 'failing') {
      if (left) failing.set(me, { failure: new Failure(named(state.failure, 'does not have what was typed last')), now: me.again })
      if (state.stuck) return
      after(pause(), left || !changed ? 'owed' : 'none')
      tries += 1
    } else if (changed) {
      state.phase = 'typing'
      after(left ? 0 : changedAt + pace - Date.now(), left ? 'owed' : 'none')
    } else {
      state.phase = 'kept'
      if (owed) after(left ? 0 : typedAt + 1000 * versionAfter() - Date.now(), 'owed')
      else if (left) me.drop()
    }
  }
  const pause = () => RESTS[Math.min(tries, RESTS.length - 1)] as number
  /** Keep what was typed on, while the writer has yet to choose, beside the other one as well. */
  const asideAgain = () => void inTurn(async () => {
    changed = false
    try {
      if (text() !== aside) await setAside(text())
    } catch {
      changed = true
      tries += 1
    }
  })
  /** Nobody is there to choose: the document keeps the other text, and this one its version. */
  function leaveApart({ mine, theirs }: Aside) {
    tellFailure({
      code: ELSEWHERE.code,
      message: `“${title}” was changed elsewhere meanwhile: your text is its version ${mine}, and it goes on with the other one, version ${theirs}`,
      hint: 'Open it to compare the two, or to bring yours back.',
    })
    me.drop()
  }
  const named = (failure: Failure | null, what: string): Issue =>
    ({ code: failure?.code ?? '', message: `“${title}” ${what}: ${failure?.message}`, hint: failure?.hint })

  const me: Keeper & { left: () => boolean } = {
    writer, state, level, id, text,
    left: () => left,
    ended: () => dropped,
    edit: () => known.edit,
    attach(given) {
      editor = given
      left = false
      if (!turns) rest()
    },
    typed() {
      typedAt = Date.now()
      if (changed && !state.stuck) return // it is on its way already
      if (!changed) changedAt = typedAt
      changed = true
      state.stuck = false
      if (!turns) rest()
    },
    seen(now) {
      title = now.title
      if (now.text === null || now.edit <= known.edit || turns || changed || maybe !== null || state.apart) return false
      const isOther = now.text !== known.text
      knows(now, now.text)
      if (!isOther) return false
      owed = false
      last = now.text
      editor?.show(now.text)
      return true
    },
    async flush() { await send('owed') },
    keepVersion: async (name) => (await send('asked', name)) as Saved,
    async again() {
      state.stuck = false
      tries = 0
      if (!state.apart) await send(left ? 'owed' : 'none')
      else asideAgain()
    },
    takeMine() {
      const its = text()
      changed = false
      return inTurn(async () => {
        try {
          const saved = await asked<Saved>('save', { text: its })
          knows({ edit: saved.edit, latest: saved.version }, its)
        } catch (error) {
          changed = true
          throw error
        }
        Object.assign(state, { phase: 'kept', failure: null, apart: null, keptAt: Date.now() })
        owed = false
        tries = 0
      })
    },
    takeTheirs: () => inTurn(async () => {
      for (;;) {
        const its = text()
        if (its !== aside) await setAside(its)
        const now = await asked<Document>('')
        if (text() !== its) continue // more was typed meanwhile
        knows(now, now.text ?? '')
        last = known.text
        editor?.show(known.text)
        changed = owed = false
        tries = 0
        Object.assign(state, { phase: 'kept', failure: null, apart: null })
        return
      }
    }),
    leave() {
      if (left) return
      last = text()
      editor = null
      left = true
      if (!turns) rest()
    },
    drop() {
      dropped = true
      clearTimeout(timer)
      failing.delete(me)
      keepers.delete(me)
      if (!keepers.size) listen(false)
    },
    hurry() {
      if (changed && !turns && state.phase === 'typing') void send('none').catch(() => {})
    },
    closing(room) {
      const its = text()
      const isKept = state.apart ? its === aside : its === known.text && maybe === null
      if (isKept) return { body: owed && !state.apart ? {} : null, safe: true }
      const writing = { base: known.edit, writer, number: number + 1 }
      const fits = (body: object) => bytesOf(body) <= room
      const safe = state.phase !== 'failing' && !tries // the last that was sent came through
      const whole = { ...writing, text: its }
      if (its.length <= room && fits(whole)) return { body: whole, safe }
      if (state.apart) return { body: null, safe: false }
      const pieces: Piece[] = [...new Set([known.text, maybe ?? known.text])].map((old) => pieceOf(old, its))
      const parts = { ...writing, pieces }
      return fits(parts) ? { body: parts, safe } : { body: null, safe: false }
    },
    closed() {
      number += 1
      if (text() !== known.text) maybe = text() // it may have come, or not
    },
  }
  if (!keepers.size) listen(true)
  keepers.add(me)
  return me
}
