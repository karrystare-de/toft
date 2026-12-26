// A page that a test closed leaves the memory. While each stayed there, a file that opens some hundred
// pages spent a third of its time collecting what it could not let go: see `setup.ts`.
import { setFlagsFromString } from 'node:v8'
import { runInNewContext } from 'node:vm'
import { expect, it } from 'vitest'
import { close, open, type ShownPage } from './page'

setFlagsFromString('--expose_gc')
const collect = runInNewContext('gc') as () => void

/** What is weakly held of a page that was opened and closed: nothing else may know it. */
async function opened(address: string): Promise<{ page: WeakRef<ShownPage>; main: WeakRef<Element> }> {
  const page = await open(address)
  const [main] = page.all('main')
  if (!main) throw new Error('no page')
  const held = { page: new WeakRef(page), main: new WeakRef<Element>(main) }
  close()
  return held
}
it('keeps nothing of the pages before the last one', async () => {
  const pages = [await opened('/l/acme/runs'), await opened('/l/acme/tasks'), await opened('/l/acme/runs')]
  await opened('/l/acme/tasks') // the browser still knows the last one: its focus, its events
  for (let i = 0; i < 3; i += 1) {
    await new Promise((soon) => setTimeout(soon)) // what a WeakRef was made of stays until its task is done
    collect()
  }
  expect(pages.map(({ page, main }) => [page.deref(), main.deref()].map((one) => one !== undefined))).toEqual(pages.map(() => [false, false]))
})
