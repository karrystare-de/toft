// Where the focus is after what had it is gone: a keyboard goes on from there.
import { afterEach, expect, it } from 'vitest'
import { artifactOf, REAL } from './answers'
import { type Answers, close, focused, open } from './page'

afterEach(close)
const LEVEL = '/api/levels/acme'
const { artifact } = artifactOf('linked')
const AT = `${LEVEL}/artifacts/${artifact.id}`
const RUN = REAL.changed.runs_made?.[0]?.run_id ?? ''
const ANSWERS: Answers = {
  [`${LEVEL}/artifacts`]: REAL.artifacts, [`${LEVEL}/artifacts/counts`]: REAL.artifact_counts, [`${LEVEL}/artifacts/words`]: REAL.words,
  [`${LEVEL}/views`]: REAL.views, [AT]: artifactOf('linked'), [`${AT}/runs`]: REAL.touched, [`POST ${AT}/visit`]: {},
  [`POST ${AT}/status`]: REAL.changed, [`POST ${LEVEL}/changes/${RUN}/undo`]: {},
}
type Page = Awaited<ReturnType<typeof open>>
const follow = async (page: Page, link: HTMLElement) => {
  link.focus()
  await page.click(link)
}

it('is at the start of a page that a link opened, and back on that link after Back', async () => {
  const page = await open('/l/acme/artifacts', ANSWERS)
  const link = () => page.the('.artifacts tbody td:first-child a', 'sales')
  await follow(page, link())
  expect(page.the('main h1', '').textContent).toBe('sales')
  expect(document.activeElement?.id).toBe('main')
  await page.press('Alt+ArrowLeft')
  expect(document.activeElement).toBe(link())
})

it('stays where it is when the reader left by the levels or the screens beside the page', async () => {
  const page = await open('/l/acme/artifacts', ANSWERS)
  await follow(page, page.the('nav a', 'Runs and jobs'))
  expect(document.activeElement?.textContent).toContain('Runs and jobs')
})

it('is not taken by the first page: the browser puts it where it was', async () => {
  await open('/l/acme/artifacts', ANSWERS)
  expect(document.activeElement).toBe(document.body)
})

it('is back where it was before the notice, once its Undo or its Hide was pressed', async () => {
  for (const name of ['Undo', 'Hide']) {
    const page = await open(`/l/acme/artifacts/${artifact.id}`, ANSWERS)
    const archive = page.button('Archive')
    archive.focus()
    await page.click(archive)
    const button = page.button(name)
    button.focus()
    await page.click(button)
    expect(focused()).toContain('Archive')
    close()
  }
})

it('goes to the page after a notice when what had it before is gone', async () => {
  const page = await open(`/l/acme/artifacts/${artifact.id}`, ANSWERS)
  await page.press('Delete')
  const undo = page.button('Undo')
  undo.focus()
  await page.click(undo)
  expect(document.activeElement?.id).toBe('main')
})

it('stays where it is when a key takes the change back', async () => {
  const page = await open(`/l/acme/artifacts/${artifact.id}`, ANSWERS)
  await page.press('Delete')
  page.button('Copy link').focus()
  await page.press('Alt+Z')
  expect(focused()).toContain('Copy link')
})
