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
// What toft changes itself is no other text: the title of what this one links to, or the lines
// carried over into a daily log. `docs` puts that in the text as it takes it, and the editor shows
// it once nothing was typed since.
import { shallowReactive } from 'vue'
import { Failure, failureOf, get, inLevel, type Issue, post } from '../../api'
import { tellFailure } from '../../notices'
import { failing } from '../../poll'
import { type Piece, pieceOf } from './piece'
import type { Aside, Document, Drafted, Made, Saved } from './shapes'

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
const NOT_RUN = new Set(['CONSOLE_STOPPED', 'CONSOLE_STOPPING', 'CONSOLE_BUSY', 'LEVEL_BUSY', 'CATALOG_BUSY', 'LEVEL_BEING_RESTORED', 'NOT_ANSWERED', 'UNREADABLE_ANSWER'])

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
  /** Why it is not kept (while two are `apart`: what was typed since is not); or, of one that is,
   * why no version of it is. */
  failure: Failure | null
  /** Whether it is sent again only once it is another text: this one would be refused again. */
  stuck: boolean
  /** Whether something typed last is in the page alone: the editor broke before it had it. */
  untaken: boolean
  /** The versions that hold this text and the other one. */
  apart: Aside | null
  /** When the document last took a text from here. */
  keptAt: number | null
  /** How often a rename changed a name in the text while it was here. */
  renames: number
  /** How often lines were carried over into what was typed, in a daily log, or taken out of it;
   * and, for the last time, which edit of the document that text was made from. */
  carries: number
  carriesSince: number
  /** The document's latest version, and whether its text is not in one yet. */
  latest: number
  draft: boolean
}
export interface Keeper {
  /** New for each: what tells its texts from another page's. */
  readonly writer: string
  readonly state: State
  readonly level: string
  /** Of its document: another once `keepAsNew` made one. */
  readonly id: string
  /** The text, also while no page shows it. */
  text: () => string
  /** Which change of the text it knows (`edit`), to ask for a later one only. */
  edit: () => number
  attach: (editor: Editing) => void
  /** A page is there again, its editor in a moment: it goes on, and doesn't end. */
  stay: () => void
  /** The writer changed the text. */
  typed: () => void
  /** The editor holds not all that was typed; or, after that, it does. */
  missed: (is: boolean) => void
  /** What the document is now: its text is shown if it is a newer one, and nothing here waits.
   * True when it took the place of the one in the editor, and it says more than another title
   * in its links (`State.renames`). */
  seen: (now: Document) => boolean
  /** Have all there is kept, in a version; it throws a `Failure` when that can't be. */
  flush: () => Promise<void>
  keepVersion: (name?: string) => Promise<Saved>
  /** Try again now. */
  again: () => Promise<void>
  /** Of two texts that were written at once, go on with this one, or the other. */
  takeMine: () => Promise<void>
  takeTheirs: () => Promise<void>
  /** Go on as the text of a new document, and what is typed while that is made too; its id.
   * `besides`: what else it is given, as `docs.new` takes it. */
  keepAsNew: (title: string, kind: string, besides?: object) => Promise<string>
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
  /** Whether that was the last that was typed or sent here. */
  told: () => boolean
}

/** All there are: of a page that is open, or whose text is not kept yet. */
export const keepers = new Set<Keeper & { left: () => boolean }>()
/** The one a page left with a text that is not kept yet. */
export const findKeeper = (level: string, id: string): Keeper | undefined =>
  [...keepers].find((one) => one.left() && one.level === level && one.id === id)
/** Have a document take what is typed of it here, before a change by one who has no keeper of it. */
export async function flushed(level: string, id: string): Promise<void> {
  await Promise.all([...keepers].filter((one) => one.level === level && one.id === id).map((one) => one.flush()))
}

const bytesOf = (body: object) => new TextEncoder().encode(JSON.stringify(body)).length

/** The browser's page closes. All is sent at `beforeunload`, when it can still ask to stay: Edge
 * ends a page that goes to another site without a `pagehide` now and then. At `pagehide` goes what
 * was typed since, or all when nothing came before it. */
export function leaveAll(event: Event): void {
  const goes = event.type === 'pagehide'
  let room = AT_CLOSE
  for (const keeper of keepers) {
    const { body, safe } = keeper.closing(room)
    if (body && !(goes && keeper.told())) {
      room -= bytesOf(body)
      post(inLevel(keeper.level, 'documents', keeper.id, 'left'), body, { keepalive: true }).catch(() => {})
      keeper.closed()
    }
    if (goes || safe) continue
    event.preventDefault()
    keeper.again().catch(() => {}) // while the browser asks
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
  let { id } = first
  const writer = crypto.randomUUID()
  const state = shallowReactive<State>({
    phase: 'kept', failure: null, stuck: false, untaken: false, apart: null, keptAt: null, renames: 0, carries: 0, carriesSince: 0, latest: first.latest, draft: first.draft,
  })
  let { title } = first
  let editor: Editing | null = null
  let last = first.text ?? '' // the text, while no editor has it
  let known = { text: last, edit: first.edit } // what the document held when it last said so
  // The edit of the document that the text here was made from. It has all that toft changed in the
  // text until then, and nothing it changed later: that came as more was typed (`baseOf`).
  let from = first.edit
  let maybe: string | null = null // what was sent since, with no word on whether it came
  let aside: string | null = null // the text that is a version of its own already
  let number = 0
  // Each change of the text here has a number. Only an answer that says a text is kept, in the
  // document or beside it, makes its number the last one kept.
  let typedNo = 0
  let sentNo = 0
  let keptNo = 0
  let toldNo = -1 // of the text the closing page sent, until this sends again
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
  const isChanged = () => typedNo !== keptNo
  /** The text to send now, and its number. */
  const taken = (): [its: string, no: number] => {
    toldNo = -1
    return [text(), (sentNo = typedNo)]
  }
  const at = (...path: string[]) => inLevel(level, 'documents', id, ...path)

  /** Ask the server: to do `what`, or with no `body` to say what the document is. */
  async function asked<T>(what: string, body?: object, path = at(what)): Promise<T> {
    const stop = new AbortController()
    const long = window.setTimeout(() => {
      Object.assign(state, { phase: 'failing', failure: new Failure(NOT_ANSWERED) })
    }, LONG)
    const end = window.setTimeout(() => stop.abort(), GIVEN_UP)
    try {
      return await (body ? post<T>(path, body, { signal: stop.signal }) : get<T>(at(), {}, stop.signal))
    } catch (error) {
      throw stop.signal.aborted ? new Failure(NOT_ANSWERED) : failureOf(error)
    } finally {
      clearTimeout(long)
      clearTimeout(end)
    }
  }
  /** The edit a text was made from: `docs` puts in it what toft changed since, and refuses it
   * when someone else wrote since. Whatever is sent says this one, and no other. */
  const baseOf = (its: string) => (its === known.text ? known.edit : from)
  /** The text here is the document's as it is now, or made from it. */
  function follows(now: { edit: number; latest: number; draft?: boolean }, its: string) {
    knows(now, its)
    from = now.edit
  }
  function knows(now: { edit: number; latest: number; draft?: boolean }, its: string) {
    known = { text: its, edit: now.edit }
    maybe = null
    Object.assign(state, { latest: now.latest, draft: now.draft ?? false })
  }
  /** `its`, the text of the change `no`, was taken as made from `base`; what the document has of
   * it, which differs when toft changed something in it. The editor shows that, but not when more
   * was typed since: what is typed there is still made from the edit before it. */
  function takes(said: { edit: number; latest: number; draft?: boolean; text?: string; renamed?: boolean }, its: string, no: number, base: number): string {
    const now = said.text ?? its
    if (said.text === undefined ? base === from : typedNo === no) from = said.edit
    knows(said, now)
    if (said.text !== undefined && typedNo === no) {
      state.carriesSince = base
      shows(now, said.renamed ? 'renames' : 'carries')
    }
    return now
  }
  /** The editor has the text the document has after a change that toft made in it. */
  function shows(its: string, why: 'renames' | 'carries') {
    last = its
    editor?.show(its)
    state[why] += 1
  }

  /** Have the document take `its`, by the operation `what`; its answer, and the edit it was sent as
   * made from. */
  async function take<T extends { kept: boolean; edit: number }>(what: string, its: string, more: object = {}): Promise<[T, base: number]> {
    for (let i = 0; i < 3; i += 1) {
      number += 1
      if (its !== known.text) maybe = its
      const base = baseOf(its)
      try {
        const said = await asked<T>(what, { ...more, text: its, base, writer, number })
        if (said.kept) {
          state.keptAt = Date.now()
          return [said, base]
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
    // the text it knows may hold what toft changed, which the one here was not made from
    if (![from === known.edit ? known.text : null, maybe, its].includes(theirs)) {
      await setAside(its)
      throw new Failure(ELSEWHERE)
    }
    follows(now, theirs)
  }
  async function setAside(its: string) {
    const apart = await asked<Aside>('aside', { text: its })
    Object.assign(state, { apart, latest: Math.max(apart.mine, apart.theirs), draft: false })
    aside = its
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

  /** Send the text there is now, and keep a version of it: when one is `owed`, or when `asked` for.
   * While two are apart it is kept beside the other one. */
  function send(version: 'none' | 'owed' | 'asked', name?: string): Promise<Saved | undefined> {
    return inTurn(async () => {
      const [its, no] = taken()
      if (state.apart) {
        await beside(its, no)
        if (left || version === 'none') return undefined
        throw new Failure(ELSEWHERE) // no version can be the document's until one is chosen
      }
      if (state.phase !== 'failing') state.phase = 'sending'
      try {
        const saved = await sent(its, no, version, name)
        Object.assign(state, { phase: 'kept', failure: null, stuck: false })
        tries = 0
        return saved
      } catch (error) {
        const failure = failureOf(error)
        if (failure.code === ELSEWHERE.code) { // it is kept beside the other one
          keptNo = no
          Object.assign(state, { failure: null, stuck: false })
          tries = 0
        } else if (keptNo !== no || NOT_RUN.has(failure.code)) {
          Object.assign(state, { phase: 'failing', failure, stuck: SAME_AGAIN.has(failure.code) })
          tries += 1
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
  async function sent(its: string, no: number, version: 'none' | 'owed' | 'asked', name?: string): Promise<Saved | undefined> {
    if (its === known.text) from = known.edit
    if (its !== known.text || maybe !== null) {
      const began = performance.now()
      const [said, base] = await take<Drafted>('draft', its)
      its = takes(said, its, no, base)
      pace = Math.min(Math.max(DRAFT_AFTER, PACE * (performance.now() - began)), SLOWEST)
      owed = said.draft
    }
    keptNo = no
    if (version === 'none' || (version === 'owed' && !owed)) return undefined
    const [saved, base] = await take<Saved>('save', its, name ? { name } : {})
    takes({ ...saved, latest: saved.version }, its, no, base)
    owed = false
    return saved
  }
  /** Keep what was typed on, while the writer has yet to choose, beside the other one as well. */
  async function beside(its: string, no: number) {
    try {
      if (its !== aside) await setAside(its)
    } catch (error) {
      const failure = failureOf(error)
      // any other failure is a run, and the next try would be one more
      Object.assign(state, { failure, stuck: !NOT_RUN.has(failure.code) })
      tries += 1
      throw failure
    }
    keptNo = no
    Object.assign(state, { failure: null, stuck: false })
    tries = 0
  }

  /** Nothing is on its way: say how things stand, and when the next thing is due. */
  function rest() {
    clearTimeout(timer)
    if (dropped) return
    const after = (ms: number, version: 'none' | 'owed') => {
      timer = window.setTimeout(() => void send(version).catch(() => {}), Math.max(ms, 0))
    }
    failing.delete(me)
    const isUnkept = state.apart ? isChanged() && text() !== aside : state.phase === 'failing'
    if (left && isUnkept && state.failure) failing.set(me, { failure: new Failure(named(state.failure, 'does not have what was typed last')), now: me.again })
    if (state.apart) {
      state.phase = 'apart'
      if (!isUnkept) {
        state.failure = null
        if (left) leaveApart(state.apart)
      } else if (!state.stuck) after(state.failure ? pause() : left ? 0 : changedAt + SLOWEST - Date.now(), 'none')
    } else if (state.phase === 'failing') {
      if (!state.stuck) after(pause(), left || !isChanged() ? 'owed' : 'none')
    } else if (isChanged()) {
      state.phase = 'typing'
      after(left ? 0 : changedAt + pace - Date.now(), left ? 'owed' : 'none')
    } else {
      state.phase = 'kept'
      if (owed) after(left ? 0 : typedAt + 1000 * versionAfter() - Date.now(), 'owed')
      else if (left) me.drop()
    }
  }
  const pause = () => RESTS[Math.min(Math.max(tries, 1), RESTS.length) - 1] as number
  /** Nobody is there to choose: the document keeps the other text, and this one its version. */
  function leaveApart({ mine, theirs }: Aside) {
    tellFailure({
      code: ELSEWHERE.code,
      message: `“${title}” was changed elsewhere meanwhile: your text is its version ${mine}, and it goes on with the other one, version ${theirs}`,
      hint: 'Open it to compare the two, or to bring yours back.',
    })
    me.drop()
  }
  /** The document has the text of the change `no`, and its page goes on from there. */
  function goesOn(no: number) {
    keptNo = no
    owed = false
    aside = null
    tries = 0
    Object.assign(state, { phase: 'kept', failure: null, stuck: false, apart: null })
  }
  const named = (failure: Failure | null, what: string): Issue =>
    ({ code: failure?.code ?? '', message: `“${title}” ${what}: ${failure?.message}`, hint: failure?.hint })

  const me: Keeper & { left: () => boolean } = {
    writer, state, level, text,
    get id() { return id },
    left: () => left,
    ended: () => dropped,
    edit: () => known.edit,
    attach(given) {
      editor = given
      left = false
      if (!turns) rest()
    },
    stay() {
      left = false
      if (!turns) rest()
    },
    typed() {
      typedAt = Date.now()
      if (typedNo === sentNo) changedAt = typedAt
      const isWaiting = isChanged() && !state.stuck
      typedNo += 1
      if (isWaiting) return // it is on its way already
      state.stuck = false
      if (!turns) rest()
    },
    missed(is) { state.untaken = is },
    seen(now) {
      if (now.id !== id) return false // it goes on as a new one
      title = now.title
      if (now.text === null || now.edit <= known.edit || turns || isChanged() || maybe !== null || state.apart) return false
      const isOther = now.text !== known.text
      follows(now, now.text)
      if (!isOther) return false
      owed = false
      if (now.renamed) {
        shows(now.text, 'renames')
        return false
      }
      last = now.text
      editor?.show(now.text)
      return true
    },
    async flush() { await send('owed') },
    keepVersion: async (name) => (await send('asked', name)) as Saved,
    async again() {
      state.stuck = false
      await send(left ? 'owed' : 'none')
    },
    takeMine: () => inTurn(async () => {
      const [its, no] = taken()
      const saved = await asked<Saved>('save', { text: its })
      follows({ edit: saved.edit, latest: saved.version }, its)
      goesOn(no)
      state.keptAt = Date.now()
    }),
    takeTheirs: () => inTurn(async () => {
      for (;;) {
        const [its, no] = taken()
        if (its !== aside) await setAside(its)
        keptNo = no
        const now = await asked<Document>('')
        if (typedNo !== no) continue // more was typed meanwhile
        follows(now, now.text ?? '')
        last = known.text
        editor?.show(known.text)
        goesOn(no)
        return
      }
    }),
    keepAsNew: (called, kind, besides) => inTurn(async () => {
      const [its, no] = taken()
      const made = await asked<Made>('new', { title: called, kind, text: its, ...besides }, inLevel(level, 'documents', 'new'))
      ;({ id, title } = made)
      follows({ edit: made.edit, latest: made.version }, its)
      goesOn(no)
      state.keptAt = Date.now()
      return id
    }),
    leave() {
      if (left) return
      last = text()
      editor = null
      state.untaken = false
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
      if (isChanged() && !turns && state.phase === 'typing') void send('none').catch(() => {})
    },
    closing(room) {
      const its = text()
      const isKept = state.apart ? its === aside : its === known.text && maybe === null
      if (isKept) return { body: owed && !state.apart ? {} : null, safe: true }
      const writing = { writer, number: number + 1 }
      const fits = (body: object) => bytesOf(body) <= room
      const safe = state.phase !== 'failing' && !tries // the last that was sent came through
      const whole = { ...writing, base: baseOf(its), text: its }
      if (its.length <= room && fits(whole)) return { body: whole, safe }
      if (state.apart) return { body: null, safe: false }
      const pieces: Piece[] = [...new Set([known.text, maybe ?? known.text])].map((old) => pieceOf(old, its))
      // made from the text they name, but for what toft changed in that and not in the one here
      const parts = { ...writing, ...(from === known.edit ? {} : { base: from }), pieces }
      return fits(parts) ? { body: parts, safe } : { body: null, safe: false }
    },
    closed() {
      number += 1
      toldNo = typedNo
      if (text() !== known.text) maybe = text() // it may have come, or not
    },
    told: () => toldNo === typedNo,
  }
  if (!keepers.size) listen(true)
  keepers.add(me)
  return me
}
