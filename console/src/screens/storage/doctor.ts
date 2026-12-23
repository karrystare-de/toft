// Doctor in a level: what the last look found, and another one when the reader asks.
import { computed, shallowRef } from 'vue'
import { get, inLevel, post } from '../../api'
import { useOneAtATime } from '../../changes'
import { attempt } from '../../notices'
import { usePoll } from '../../poll'
import { useKept } from '../../visits'
import type { Doctor, Finding, Look } from './shapes'

/** What counts as a finding: not what a doctor only mentions. */
export const findingsOf = ({ issues }: Doctor): Finding[] => issues.filter(({ kind }) => kind !== 'note')
export const notesOf = ({ issues }: Doctor): Finding[] => issues.filter(({ kind }) => kind === 'note')
export const howMany = (doctor: Doctor): number => findingsOf(doctor).length + doctor.more
/** `storage` for `storage.doctor`: whose it is. */
export const moduleOf = ({ operation }: Pick<Doctor, 'operation'>): string => operation.replace(/\.doctor$/, '')
export const goesOn = ({ state }: Doctor): boolean => state === 'waiting' || state === 'running'

export function useLook(level: string) {
  const look = shallowRef<Look | null>(null)
  const known = shallowRef(false)
  useKept('look', look)
  /** Whether some doctor has not ended yet. */
  const going = computed(() => !!look.value && (look.value.going || look.value.doctors.some(goesOn)))
  const { now } = usePoll<{ look: Look | null }>({
    ask: (signal) => get(inLevel(level, 'storage', 'doctor'), {}, signal),
    got: (answer) => {
      look.value = answer.look
      known.value = true
    },
    every: () => (going.value ? 1000 : 15_000),
  })
  const { alone, making } = useOneAtATime()
  let once = crypto.randomUUID()
  /** Look again. One press is one look: one that got no answer is asked for again as itself. */
  const run = (): Promise<void> | undefined => {
    if (look.value?.going) return undefined
    return alone(async () => {
      if (!await attempt(() => post(inLevel(level, 'storage', 'doctor'), { once }))) return
      once = crypto.randomUUID()
      await now()
    })
  }
  const busy = computed(() => (look.value?.going ? 'Doctor is looking' : making.value && 'Doctor is starting'))
  const found = computed(() => look.value?.doctors.reduce((sum, doctor) => sum + howMany(doctor), 0) ?? null)
  return { look, known, going, busy, found, run, now }
}
