// Draws diagrams beside the page: one that takes long stops neither the typing nor the page, and
// one that takes too long is ended with it (`draw.ts`).
import { render } from './render'

export interface Asked { id: number; text: string }

const page = globalThis as unknown as { postMessage: (said: object) => void; onmessage: ((event: MessageEvent<Asked>) => void) | null }
page.onmessage = async ({ data: { id, text } }) => {
  page.postMessage({ id, drawn: await render(text) })
}
page.postMessage({ ready: true })
