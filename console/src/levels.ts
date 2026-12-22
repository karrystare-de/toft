// The levels there are: personal and every tenant. Which one the page is in is in its address.
import { shallowRef } from 'vue'
import { get } from './api'

export interface Level {
  name: string
  display_name: string | null
  status: string
  current: boolean
}
export interface Start {
  levels: Level[]
  selected: string | null
  /** What a toft command starts with, as the owner types it (`TypedCommand`). */
  toft: string
  version: string
}

export const start = shallowRef<Start | null>(null)

export async function loadStart(signal?: AbortSignal): Promise<Start> {
  return get<Start>('/api/start', {}, signal)
}

/** The level the page opens in: the one named at the start, the one the shell is in, or the
 * first there is (personal). */
export const firstLevel = ({ levels, selected }: Start): string | null =>
  selected ?? levels.find((l) => l.current)?.name ?? levels[0]?.name ?? null

export const labelOf = (level: string): string => (level === 'personal' ? 'Personal' : level)
