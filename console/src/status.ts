// How a run ended, or that it still runs: every status there is, in the order they are listed.
const LABELS: Record<string, string> = {
  running: 'running', success: 'succeeded', partial: 'partial', failed: 'failed',
  cancelled: 'cancelled', interrupted: 'interrupted', dry_run: 'dry run',
}
export const STATUSES = Object.keys(LABELS)
export const statusLabel = (status: string): string => LABELS[status] ?? status
/** Whether it came to its end and did what it was asked for. One that was stopped may name no error. */
export const wentWell = (status: string | undefined): boolean => status === 'success' || status === 'partial'
