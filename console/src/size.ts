const UNITS = ['B', 'KiB', 'MiB', 'GiB', 'TiB']

/** Bytes as people read them, and as toft's reports write them: `512 B`, `3.0 MiB`. */
export function humanSize(bytes: number): string {
  let size = bytes
  let unit = 0
  while (size >= 1024 && unit < UNITS.length - 1) {
    size /= 1024
    unit += 1
  }
  return unit ? `${size.toFixed(1)} ${UNITS[unit]}` : `${bytes} B`
}
