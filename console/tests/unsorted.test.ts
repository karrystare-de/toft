// The word "unsorted" on what waits in the Inbox, wherever else it shows, and how one files it there.
import { afterEach, expect, it, vi } from 'vitest'
import { notice } from '../src/notices'
import { SAMPLES } from './addresses'
import { artifactOf, REAL, taskOf } from './answers'
import { type Answers, close, open, settled, undoneBy } from './page'

afterEach(close)
const AT = '/api/levels/acme'
const SORTS: Answers = { [`POST ${AT}/inbox/sort`]: () => ({ ...REAL.inbox.sorted, ...undoneBy() }) }
const LINE = 'It waits in the Inbox to be sorted.'
const page = async (address: string, answers: Answers) => {
  const shown = await open(address, { ...SORTS, ...answers })
  await vi.dynamicImportSettled()
  await settled()
  return shown
}

const { document } = REAL.documents
const TASK = taskOf('waiting')
const ARTIFACT = artifactOf('linked')
it.each([
  ['an artifact', '/l/acme/artifacts/A', 'A', (unsorted: boolean) => ({ [`${AT}/artifacts/A`]: { ...ARTIFACT, artifact: { ...ARTIFACT.artifact, id: 'A', unsorted } } })],
  ['a document', `/l/acme/documents/${document.id}`, document.id, (unsorted: boolean) => ({
    ...SAMPLES['documents/:id']?.answers, [`${AT}/artifacts/${document.id}`]: { ...ARTIFACT, artifact: { ...ARTIFACT.artifact, id: document.id, unsorted } },
  })],
  ['a task', '/l/acme/tasks/T', 'T', (unsorted: boolean) => ({ [`${AT}/tasks/T`]: { ...TASK, id: 'T', unsorted } })],
] as const)('is on the page of %s, and one press files it as it is', async (_what, address, id, answers) => {
  const shown = await page(address, answers(true))
  expect(shown.text).toContain(LINE)
  Object.assign(shown.answers, answers(false))
  const it = shown.button('File it as it is')
  it.focus()
  await shown.click(it)
  expect(shown.of('/inbox/sort', 'POST').map(({ body }) => body)).toEqual([{ captures: [id] }])
  expect(notice.value?.text).toContain('is sorted: it is in the Inbox no more (inbox.sort)')
  expect([!!notice.value?.undo, shown.text.includes(LINE)]).toEqual([true, false])
  // the button is gone: the focus is on what comes after it, so that Tab goes on from there
  expect(window.document.activeElement?.matches('main :is(a, button, input, textarea, select, [tabindex])')).toBe(true)
})
it('is on no page of one that is sorted, or of Personal’s in a tenant', async () => {
  const theirs = { ...TASK, id: 'personal:T', level: 'personal', read_only: true, unsorted: false }
  const shown = await page('/l/acme/tasks/personal%3AT', { [`${AT}/tasks/personal%3AT`]: theirs })
  expect(shown.text).not.toContain(LINE)
  close()
  const its = { ...ARTIFACT, artifact: { ...ARTIFACT.artifact, id: 'personal:A', unsorted: true } }
  const artifact = await page('/l/acme/artifacts/personal%3AA', { [`${AT}/artifacts/personal%3AA`]: its })
  expect([artifact.text.includes('Change it at the Personal level'), artifact.text.includes(LINE)]).toEqual([true, false])
})
it('is a mark in the lists, and a filter of artifacts and of the search', async () => {
  const [line] = REAL.artifacts.artifacts
  const listed = await page('/l/acme/artifacts', { [`${AT}/artifacts`]: { artifacts: [{ ...line, unsorted: true }, { ...line, id: 'B', unsorted: false }], more: false } })
  expect(listed.all('tbody .pill').filter((one) => one.textContent === 'unsorted')).toHaveLength(1)
  await listed.click(listed.button('Unsorted'))
  expect(listed.of('/acme/artifacts').at(-1)?.query).toMatchObject({ unsorted: 'true' })
  close()
  const search = await open('/l/acme/search', { [`${AT}/search`]: { artifacts: [], more: false } }, { text: 'sales' })
  await settled()
  await search.click(search.button('Unsorted'))
  expect(search.of('/search').at(-1)?.query).toMatchObject({ unsorted: 'true' })
  await search.click(search.button('Clear filters'))
  expect(search.of('/search').at(-1)?.query.unsorted).toBeFalsy()
  close()
  const [task] = REAL.tasks.found.tasks
  for (const show of ['', '?show=list']) {
    const tasks = await page(`/l/acme/tasks${show}`, { [`${AT}/tasks`]: { ...REAL.tasks.found, tasks: [{ ...task, unsorted: true }, { ...task, id: 'U', unsorted: false }] } })
    expect(tasks.all('main .pill').filter((one) => one.textContent === 'unsorted')).toHaveLength(1)
    close()
  }
})
