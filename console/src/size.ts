const UNITS = ['B', 'KiB', 'MiB', 'GiB', 'TiB']

/** The largest unit that `bytes` has one of, and how many bytes one is. */
export function unitOf(bytes: number): { unit: string; each: number } {
  let [each, at] = [1, 0]
  while (bytes / each >= 1024 && at < UNITS.length - 1) {
    each *= 1024
    at += 1
  }
  return { unit: UNITS[at] ?? '', each }
}

/** Bytes as people read them, and as toft's reports write them: `512 B`, `3.0 MiB`. */
export function humanSize(bytes: number): string {
  const { unit, each } = unitOf(bytes)
  return `${each > 1 ? (bytes / each).toFixed(1) : bytes} ${unit}`
}
