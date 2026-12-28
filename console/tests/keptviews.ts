// A stand-in for a level that keeps saved views, as the console does, each change with its Undo.
import { REAL } from './answers'
import { type Answers, type Asked, refused, undoneBy } from './page'

const AT = '/api/levels/acme'
/** A server that keeps views. */
export function keeping(first: object[], besides: object = {}) {
  const kept = new Map(first.map((view) => [(view as { name: string }).name, view]))
  const [views] = REAL.views.views
  const took = (body: unknown) => body as { name: string }
  /** Do it; an undo gives back what was there, unless it was changed since. */
  const doing = (name: string, to: object | null) => {
    const was = kept.get(name)
    if (to) kept.set(name, to)
    else kept.delete(name)
    return undoneBy(() => {
      if (kept.get(name) !== (to ?? undefined)) return refused(409, 'CHANGED_SINCE', `the view ${name} was changed since`, 'Change it.', { over: true })
      if (was) kept.set(name, was)
      else kept.delete(name)
      return {}
    }, { operation: 'artifacts.views' })
  }
  return {
    kept,
    answers: {
      [`${AT}/views`]: () => ({ views: [...kept.values()], pins: [], recent: [], ...besides }),
      [`POST ${AT}/views/save`]: ({ body }: Asked) => {
        const pinned = (kept.get(took(body).name) as { pinned?: boolean } | undefined)?.pinned ?? false
        return doing(took(body).name, { ...views, ...took(body), pinned })
      },
      [`POST ${AT}/views/delete`]: ({ body }: Asked) => doing(took(body).name, null),
      [`POST ${AT}/views/pin`]: ({ body }: Asked) => doing(took(body).name, { ...kept.get(took(body).name), pinned: true }),
      [`POST ${AT}/views/unpin`]: ({ body }: Asked) => doing(took(body).name, { ...kept.get(took(body).name), pinned: false }),
    } as Answers,
  }
}
export const view = (name: string, more = {}) => ({ name, filter: {}, columns: [], sort: null, pinned: false, artifacts: 1, ...more })
