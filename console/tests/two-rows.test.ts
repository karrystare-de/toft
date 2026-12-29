// A list with a button in each row that does something at once: two rows that are pressed quickly are two
// changes, one after the other, and a second press on the same row is none. A new list of that sort gets
// its line in `LISTS`.
import { afterEach, describe, expect, it } from 'vitest'
import { artifactOf, initiativeOf, REAL, taskOf } from './answers'
import { A_WEEK, FILES_IT, SAMPLES } from './addresses'
import { type Answers, type Asked, close, later, open, settled, type ShownPage, undoneBy } from './page'

afterEach(close)
const LEVEL = '/api/levels/acme'

interface List {
  name: string
  at: string
  answers: Answers
  /** What shows the list on that page. */
  go?: (page: ShownPage) => Promise<unknown>
  /** What the buttons of two rows say. */
  says: [string, string]
  /** What each sends, and what is said to it. */
  sends: [string, string]
  /** What tells the two apart when they are sent to one address. */
  of?: (body: object) => unknown
  told?: object
}

const sample = (path: string): Answers => SAMPLES[path]?.answers ?? {}
const TRASH = REAL.trash.list.trash.filter(({ back }) => back === 'storage.restore')
const [ONE, OTHER] = TRASH as [typeof TRASH[number], typeof TRASH[number]]
const files = REAL.library.list.files.slice(0, 2).map((one) => ({ ...one, status: 'trashed', restore_by: '2027-01-21T14:00:00.000+00:00' }))
const [old] = REAL.documents.trash.documents
const papers = ['Old plan', 'Older plan'].map((title, at) => ({ ...old, title, id: `P${at}` }))
const [guess] = REAL.inbox.found.captures.filter(({ suggested }) => suggested === 'idea')
const guesses = ['By SCN', 'By key'].map((name, at) => ({ ...guess, name, id: `C${at}` }))
const linked = artifactOf('linked')
const ID = linked.artifact.id
const [mine] = linked.links.filter((link) => link.written_by === 'owner')
const links = ['first', 'second'].map((name) => ({ ...mine, name, link_id: name }))
const its = ['Billing', 'Audit'].map((name, at) => ({ id: `I${at}`, name, link_id: `K${at}` }))
const MOVING = initiativeOf('moving')
const steps = taskOf('with_subtasks')
const [sub] = steps.subtasks
const subs = ['Ask Ana', 'Ask Bo'].map((title, at) => ({ ...sub, title, status: 'open', id: `S${at}` }))
const theirs = ['decision', 'runbook'].map((name, at) => ({ ...REAL.templates.list.personal[0], name: `personal:${name}`, id: `personal:T${at}`, here: null }))
const { open: toDecide } = REAL.weekly.whole.open
const grant = toDecide?.tasks[0]
const openIs = (more: object): Answers => ({ ...A_WEEK, [`${LEVEL}/review/this/open`]: { ...REAL.weekly.whole.open, open: { ...toDecide, ...more } } })
const chores = ['Ask for leave', 'Ask for keys'].map((title, at) => ({ ...grant, title, id: `W${at}`, steps: [] }))
const given = (type: string, more: object = {}): Answers => ({
  [`${LEVEL}/artifacts/${ID}`]: { ...linked, artifact: { ...linked.artifact, type, tags: ['one', 'two'] }, links }, [`${LEVEL}/artifacts/words`]: REAL.words,
  [`POST ${LEVEL}/artifacts/${ID}/visit`]: {}, [`${LEVEL}/initiatives/of/${ID}`]: { id: ID, initiatives: its }, ...more,
})
const failed = ['one', 'other'].map((about) => ({ ...REAL.today.whole.failures.failures?.runs[0], operation: 'query.run', about, run_id: about }))
const theTasks = (body: object) => (body as { tasks: string[] }).tasks[0]
const theThings = (body: object) => (body as { things: string[] }).things[0]
const lost = REAL.documents.broken.places.find(({ why }) => why === 'trash')
const secrets = ['dwh', 'partner']
const PAPER = REAL.documents.document
const [saying] = REAL.documents.unlinked.documents

const LISTS: List[] = [
  {
    name: 'Trash', at: 'storage/trash', answers: { ...sample('storage/trash'), [`${LEVEL}/storage/trash`]: { ...REAL.trash.list, trash: TRASH } },
    says: [`Restore ${ONE.name}`, `Restore ${OTHER.name}`], sends: [`${LEVEL}/commands/storage.restore/start`, `${LEVEL}/commands/storage.restore/start`],
    of: (body) => (body as { params: { trash_id: string } }).params.trash_id, told: { problems: [], asks: [], started: 'Z' },
  },
  {
    name: 'the Library’s trash', at: 'library?status=trashed', answers: { [`${LEVEL}/library`]: { ...REAL.library.list, files } },
    says: [`Restore ${files[0]?.title}`, `Restore ${files[1]?.title}`], sends: [`${LEVEL}/library/${files[0]?.id}/restore`, `${LEVEL}/library/${files[1]?.id}/restore`],
  },
  {
    name: 'the trash of the documents', at: 'knowledge?status=trashed', answers: { [`${LEVEL}/documents`]: { documents: papers, more: false }, [`${LEVEL}/documents/words`]: REAL.documents.words },
    says: ['Restore Old plan', 'Restore Older plan'], sends: [`${LEVEL}/documents/P0/restore`, `${LEVEL}/documents/P1/restore`],
  },
  {
    name: 'the suggestions of the Inbox', at: 'inbox', answers: { ...FILES_IT, [`${LEVEL}/inbox`]: { ...REAL.inbox.found, captures: guesses, waiting: 2 } },
    says: ['Use it for By SCN', 'Use it for By key'], sends: [`${LEVEL}/inbox/sort`, `${LEVEL}/inbox/sort`], of: (body) => (body as { captures: string[] }).captures[0], told: REAL.inbox.sorted,
  },
  { name: 'the links of an artifact', at: `artifacts/${ID}`, answers: given('scope'), says: [`Remove ${mine?.type} first`, `Remove ${mine?.type} second`], sends: [`${LEVEL}/links/first/unlink`, `${LEVEL}/links/second/unlink`] },
  {
    name: 'the tags of an artifact', at: `artifacts/${ID}`, answers: given('scope'), says: ['Remove the tag one', 'Remove the tag two'],
    sends: [`${LEVEL}/artifacts/${ID}/untag`, `${LEVEL}/artifacts/${ID}/untag`], of: (body) => (body as { tags: string[] }).tags[0],
  },
  {
    name: 'the initiatives that a thing is in', at: `artifacts/${ID}`, answers: given('scope'), says: ['Take it out of Billing', 'Take it out of Audit'],
    sends: [`${LEVEL}/initiatives/I0/unlink`, `${LEVEL}/initiatives/I1/unlink`], told: REAL.initiatives.unlinked,
  },
  {
    name: 'what belongs to an initiative', at: `initiatives/${MOVING.id}`, answers: sample('initiatives/:id'), says: ['Take Billing on ORA7 out', 'Take invoices out'],
    sends: [`${LEVEL}/initiatives/${MOVING.id}/unlink`, `${LEVEL}/initiatives/${MOVING.id}/unlink`], of: theThings, told: REAL.initiatives.unlinked,
  },
  {
    name: 'the tasks of an initiative', at: `initiatives/${MOVING.id}`, answers: sample('initiatives/:id'), says: ['Mark done: Copy the invoices', 'Mark done: Ask for the keys'],
    sends: [`${LEVEL}/tasks/status`, `${LEVEL}/tasks/status`], of: theTasks, told: REAL.tasks.done,
  },
  {
    name: 'the texts that say a document’s title', at: `documents/${PAPER.id}`, answers: {
      [`${LEVEL}/documents/words`]: REAL.documents.words, [`${LEVEL}/documents/${PAPER.id}`]: PAPER, [`${LEVEL}/artifacts/${PAPER.id}`]: REAL.documents.linked,
      [`POST ${LEVEL}/artifacts/${PAPER.id}/visit`]: {}, [`${LEVEL}/documents/${PAPER.id}/unlinked`]: { ...REAL.documents.unlinked, documents: ['Plan', 'Runbook'].map((title, at) => ({ ...saying, title, id: `U${at}`, places: saying?.places.slice(0, 1) })) },
    },
    go: (page) => page.press('Alt+B'), says: ['Link it in Plan', 'Link it in Runbook'], sends: [`${LEVEL}/documents/U0/link_mention`, `${LEVEL}/documents/U1/link_mention`], told: REAL.documents.mentioned,
  },
  ...[
    { name: 'the notes that a document’s links would lead to', says: ['New note “Ana”', 'New note “Bo”'], sends: [`${LEVEL}/documents/new`, `${LEVEL}/documents/new`], of: (body: object) => (body as { title: string }).title, broken: ['Ana', 'Bo'].map((title, letter) => ({ ...lost, letter, why: 'nobody', of: null, fixes: [], new: title })) },
    { name: 'the documents in the trash that a document’s links lead to', says: ['Restore “Ana”', 'Restore “Bo”'], sends: [`${LEVEL}/documents/B0/restore`, `${LEVEL}/documents/B1/restore`], broken: ['Ana', 'Bo'].map((name, letter) => ({ ...lost, letter, why: 'trash', of: { ...lost?.of, name, id: `B${letter}`, type: 'document' }, fixes: [], new: null })) },
  ].map(({ broken, says: [first = '', second = ''], sends: [one = '', other = ''], ...list }): List => ({
    ...list, says: [first, second], sends: [one, other], at: `documents/${PAPER.id}`, answers: {
      [`${LEVEL}/documents/words`]: REAL.documents.words, [`${LEVEL}/documents/${PAPER.id}`]: { ...PAPER, draft: false }, [`${LEVEL}/artifacts/${PAPER.id}`]: REAL.documents.linked,
      [`POST ${LEVEL}/artifacts/${PAPER.id}/visit`]: {}, [`${LEVEL}/documents/${PAPER.id}/broken_links`]: { edit: PAPER.edit, places: broken, more: 0 },
    },
    go: (page) => page.press('Alt+L'), told: REAL.documents.made,
  })),
  {
    name: 'the subtasks of a task', at: `tasks/${steps.id}`, answers: { [`${LEVEL}/tasks/${steps.id}`]: { ...steps, subtasks: subs } }, says: ['Mark done: Ask Ana', 'Mark done: Ask Bo'],
    sends: [`${LEVEL}/tasks/status`, `${LEVEL}/tasks/status`], of: theTasks, told: REAL.tasks.done,
  },
  {
    name: 'Personal’s templates', at: 'templates', answers: { [`${LEVEL}/templates`]: { ...REAL.templates.list, personal: theirs } }, says: ['Use here: decision', 'Use here: runbook'],
    sends: [`${LEVEL}/use`, `${LEVEL}/use`], of: (body) => (body as { of: string }).of,
  },
  {
    name: 'the tenants that are archived', at: 'tenants', answers: sample('tenants'), says: ['Bring back old', 'Bring back Gamma Sons'], sends: ['/api/tenants/old/unarchive', '/api/tenants/gamma/unarchive'],
    told: { already: false, run_id: 'R' },
  },
  {
    name: 'the failures of the day', at: 'today', answers: { ...sample('today'), [`${LEVEL}/today/failures`]: { ...REAL.today.whole.failures, failures: { ...REAL.today.whole.failures.failures, runs: failed } } },
    says: ['Seen: query.run one', 'Seen: query.run other'], sends: [`${LEVEL}/today/seen`, `${LEVEL}/today/seen`], of: (body) => (body as { runs: string[] }).runs[0], told: REAL.today.seen,
  },
  {
    name: 'the open tasks of the week', at: 'review', answers: openIs({ tasks: chores }), says: ['Drop Ask for leave', 'Drop Ask for keys'],
    sends: [`${LEVEL}/tasks/status`, `${LEVEL}/tasks/status`], of: theTasks, told: REAL.tasks.done,
  },
  {
    name: 'the captures of the week', at: 'review', answers: openIs({ captures: guesses }), says: ['Delete By SCN', 'Delete By key'],
    sends: [`${LEVEL}/inbox/delete`, `${LEVEL}/inbox/delete`], of: (body) => (body as { captures: string[] }).captures[0], told: REAL.inbox.deleted,
  },
  {
    // the clipboard holds one secret: that of the last press
    name: 'the secrets of the Vault', at: 'vault', answers: { ...sample('vault'), [`${LEVEL}/vault`]: { profiles: REAL.vault.list.profiles.map((one) => (secrets.includes(one.name) ? { ...one, secret: 'set', environment: null } : one)) } },
    says: ['of dwh, without showing it', 'of partner, without showing it'], sends: [`${LEVEL}/vault/profile/dwh/copy`, `${LEVEL}/vault/profile/partner/copy`], told: REAL.vault.copied,
  },
]

/** The list on a server that says of each change that it is done only when it is let (`go`). */
async function slowly({ at, answers, go: show, sends, of = () => '', told = {} }: List) {
  const sent: string[] = []
  const waits: (() => void)[] = []
  const held = Object.fromEntries(sends.map((path) => [`POST ${path}`, ({ body }: Asked) => new Promise((done) => {
    sent.push(`${path} ${String(of(body as object ?? {}))}`.trim())
    waits.push(() => done({ ...told, ...undoneBy() }))
  })]))
  const ended = { [`${LEVEL}/started/Z`]: { ended: true, run_id: 'R', status: 'success', report: { scope: 'old', path: null, kind: 'scope' }, errors: [], warnings: [], cut: {}, ...undoneBy() } }
  const page = await open(`/l/acme/${at}`, { ...answers, ...ended, ...held })
  await show?.(page)
  return { page, sent, go: async () => { waits.shift()?.(); await settled() } }
}
const PRESSED = 'main button, main input[type=checkbox]'
const press = async (page: ShownPage, says: string) => page.click(page.the(PRESSED, says))

describe('two rows that are pressed quickly', () => {
  it.each(LISTS)('are two changes, one after the other, and one that is pressed twice is one: $name', async (list) => {
    const { page, sent, go } = await slowly(list)
    const [one, other] = list.says
    await press(page, one)
    expect(sent).toHaveLength(1)
    await press(page, other)
    await press(page, other)
    await press(page, one)
    expect(sent).toHaveLength(1) // they wait for the first
    await go()
    expect(sent).toHaveLength(2)
    await press(page, one) // right after it was done
    await go()
    await later(300)
    await press(page, other)
    await go()
    expect(sent).toHaveLength(2)
    expect(new Set(sent).size).toBe(2)
    expect(sent[0]?.startsWith(list.sends[0])).toBe(true)
    expect(sent[1]?.startsWith(list.sends[1])).toBe(true)
  })
  it.each(LISTS)('are one when it was a double click, and the next row stood there by the second: $name', async (list) => {
    const { page, sent, go } = await slowly(list)
    const clickAt = async (says: string, y: number) => {
      page.the(PRESSED, says).dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, detail: 1, clientX: 20, clientY: y }))
      await settled()
    }
    await clickAt(list.says[0], 200)
    await go()
    await clickAt(list.says[1], 201)
    expect(sent).toHaveLength(1)
    await clickAt(list.says[1], 240) // another place: it is meant
    expect(sent).toHaveLength(2)
  })
})
