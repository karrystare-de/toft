// Where each node of a picture goes: linked ones near each other, none on another. Nothing in it
// is by chance and no motion shows: the same nodes and links always come to the same places.
export interface Point { x: number; y: number }
export type Places = ReadonlyMap<string, Point>

const STEPS = 200 // it always ends: each step moves less than the one before
const LINK = 90 // px between two linked nodes, before the others push them
const PUSH = 900
const FAR = 400 // px: what is further away pushes no more
const PULL = 0.05 // to the middle, so that what has no link stays in sight
const APART = 46 // px, at least, between any two
const SLOWER = 0.6 // of its speed, what a node keeps to the next step

/** A number of `id` alone, 0 to 1 (FNV-1a), another one for each `salt`. */
function numberOf(id: string, salt: number): number {
  let hash = 0x811c9dc5 ^ salt
  for (let at = 0; at < id.length; at += 1) hash = Math.imul(hash ^ id.charCodeAt(at), 0x01000193)
  hash = Math.imul(hash ^ (hash >>> 15), 0x2c1b3c6d)
  return ((hash ^ (hash >>> 13)) >>> 0) / 0xffffffff
}

interface Body extends Point {
  id: string
  /** What its next step moves it by. */
  dx: number
  dy: number
  /** It stays where it is. */
  still: boolean
  joins: number
}

export interface Placing {
  /** Go on for about `ms`, so that the page is never kept waiting; whether there is more to do. */
  go: (ms: number) => boolean
  places: () => Map<string, Point>
}

/** Place `ids`, joined by `links` (each two of them). One that is `known` stays exactly where it is,
 * and the others find their place around it. */
export function place(ids: readonly string[], links: readonly (readonly [string, string])[], known: Places = new Map()): Placing {
  const names = [...new Set(ids)].sort() // the order they are given in changes nothing
  const side = Math.sqrt(names.length) * LINK
  const bodies = names.map((id): Body => {
    const at = known.get(id) ?? { x: (numberOf(id, 1) - 0.5) * side, y: (numberOf(id, 2) - 0.5) * side }
    return { id, x: at.x, y: at.y, dx: 0, dy: 0, still: known.has(id), joins: 0 }
  })
  const byId = new Map(bodies.map((body) => [body.id, body]))
  const joined = new Map<string, [Body, Body]>() // two of them once, however many links they have
  for (const [one, other] of links) {
    const [a, b] = one < other ? [byId.get(one), byId.get(other)] : [byId.get(other), byId.get(one)]
    if (a && b && a !== b) joined.set(`${a.id} ${b.id}`, [a, b])
  }
  const pairs = [...joined.keys()].sort().flatMap((key) => { const pair = joined.get(key); return pair ? [pair] : [] })
  for (const pair of pairs) for (const body of pair) body.joins += 1
  // a new one starts beside what it is linked to, when that has its place
  for (const [a, b] of pairs) {
    if (a.still === b.still) continue
    const [here, there] = a.still ? [b, a] : [a, b]
    here.x = there.x + (numberOf(here.id, 1) - 0.5) * LINK
    here.y = there.y + (numberOf(here.id, 2) - 0.5) * LINK
  }

  function step(heat: number): void {
    for (const [a, b] of pairs) {
      const [x, y] = [b.x - a.x, b.y - a.y]
      const far = Math.sqrt(x * x + y * y) || 1
      const pull = ((far - LINK) / far) * heat / Math.min(a.joins, b.joins)
      const share = a.joins / (a.joins + b.joins) // the one with more links moves less
      b.dx -= x * pull * share
      b.dy -= y * pull * share
      a.dx += x * pull * (1 - share)
      a.dy += y * pull * (1 - share)
    }
    bodies.forEach((a, at) => {
      for (let after = at + 1; after < bodies.length; after += 1) {
        const b = bodies[after]
        if (!b) break
        let x = b.x - a.x
        const y = b.y - a.y
        if (x === 0 && y === 0) x = 1e-3 * (after - at) // on one spot: apart, the same way each time
        const square = x * x + y * y
        if (square > FAR * FAR) continue
        let push = (PUSH * heat) / Math.max(square, 100)
        if (square < APART * APART) push += (APART / Math.sqrt(square) - 1) * 0.5
        a.dx -= x * push
        a.dy -= y * push
        b.dx += x * push
        b.dy += y * push
      }
      a.dx -= a.x * PULL * heat
      a.dy -= a.y * PULL * heat
    })
    for (const body of bodies) {
      if (!body.still) {
        body.x += body.dx
        body.y += body.dy
      }
      body.dx *= SLOWER
      body.dy *= SLOWER
    }
  }

  let done = bodies.every(({ still }) => still) ? STEPS : 0
  return {
    go(ms) {
      const until = performance.now() + ms
      while (done < STEPS && performance.now() < until) {
        step((1 - done / STEPS) ** 1.5)
        done += 1
      }
      return done < STEPS
    },
    places: () => new Map(bodies.map(({ id, x, y }) => [id, { x, y }])),
  }
}
