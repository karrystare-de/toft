// How a look of Doctor is read.
import type { Doctor, Finding, Look } from './shapes'

/** What counts as a finding: not what a doctor only mentions. */
export const findingsOf = ({ issues }: Doctor): Finding[] => issues.filter(({ kind }) => kind !== 'note')
export const notesOf = ({ issues }: Doctor): Finding[] => issues.filter(({ kind }) => kind === 'note')
export const howMany = (doctor: Doctor): number => findingsOf(doctor).length + doctor.more
export const howManyIn = (look: Look): number => look.doctors.reduce((sum, doctor) => sum + howMany(doctor), 0)
/** `storage` for `storage.doctor`: whose it is. */
export const moduleOf = ({ operation }: Pick<Doctor, 'operation'>): string => operation.replace(/\.doctor$/, '')
export const goesOn = ({ state }: Doctor): boolean => state === 'waiting' || state === 'running'
