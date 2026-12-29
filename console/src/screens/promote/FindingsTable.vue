<script setup lang="ts">
// What the last scan found in a copy, each with something else to put in its place. A credential
// is never shown: only what kind of one it is.
import { computed, ref } from 'vue'
import KeyButton from '../../components/KeyButton.vue'
import { many as counted, number, visible } from '../../text'
import { coveredIn, Lines, placed } from './lines'
import type { Copy, Finding } from './shapes'
import type { Promote } from './store'
import { kindOf } from './words'
import { textOf } from './work'

const props = defineProps<{ promote: Promote; copy: Copy }>()
const emit = defineEmits<{ line: [Finding] }>()
const { now } = props.promote
const MOST = 100 // rows: nobody works through more at once
const LONGEST = 80 // letters shown on each side of what matched

interface Row { finding: Finding; line: number; left: boolean; before: string; hit: string; after: string; whole: string; credential: string | null }
const rows = computed<Row[]>(() => {
  const parts = new Map(props.copy.parts.map(({ name, text }) => [name, text]))
  const found = props.copy.findings.slice(0, MOST)
  const left = new Map<Finding, number | null>()
  for (const part of new Set(found.map((finding) => finding.part))) {
    const [was, is] = [parts.get(part) ?? null, textOf(now.value, props.copy.id, part)]
    const here = found.filter((finding) => finding.part === part)
    if (was === null || is === null) continue
    const lines = new Lines(is)
    placed(here, was, is).forEach((mark, at) => left.set(here[at] as Finding, mark && lines.of(mark.from) + 1))
  }
  return found.map((finding) => {
    const text = parts.get(finding.part) ?? ''
    const { start, end, first, last } = finding
    const hit = text.slice(start, end)
    const line = left.get(finding)
    return {
      finding, hit, whole: text.slice(first, last), line: line ?? finding.line, left: line !== null,
      before: (start - first > LONGEST ? '…' : '') + text.slice(Math.max(first, start - LONGEST), start),
      after: text.slice(end, Math.min(last, end + LONGEST)) + (last - end > LONGEST ? '…' : ''),
      credential: finding.kind === 'credential' ? coveredIn(hit) ?? 'credential' : null,
    }
  })
})
const many = computed(() => props.copy.parts.length > 1)
const head = computed(() => counted(props.copy.count, 'finding') + (props.promote.isStale(props.copy.id) ? ' at the last scan' : ''))
const aOf = (credential: string) => `${/^[aeiou]/.test(credential) ? 'an' : 'a'} ${credential}`

/** What the owner typed for each, by what it is for: a scan leaves it there. */
const typed = ref<Record<string, string>>({})
const keyOf = ({ finding, whole }: Row) => `${finding.kind} ${whole}`
const namedIn = ({ credential, whole }: Row) => (credential ? 'the credential' : visible(whole))
function put(row: Row): void {
  if (props.promote.replaceIt(props.copy.id, row.whole, typed.value[keyOf(row)] ?? '')) typed.value[keyOf(row)] = ''
}
</script>

<template>
  <section class="card flush" aria-label="What was found">
    <div class="card-head"><b>{{ head }}</b> <span class="muted small">Say something else in the copy, or leave the whole thing out</span></div>
    <div class="scroll">
      <table class="found" :class="{ 'by-file': many }" aria-label="What was found">
        <thead><tr><th scope="col">What</th><th scope="col">Line</th><th scope="col">What matched</th><th scope="col">Put this in its place</th></tr></thead>
        <tbody>
          <tr v-for="(row, at) in rows" :key="at" :class="{ 'is-past': !row.left }">
            <td><span class="pill" :class="row.left ? 'is-failed' : 'is-quiet'">{{ kindOf(row.finding.kind).label }}</span></td>
            <td>
              <KeyButton v-if="row.whole" alike look="bare" class="mono line-link" @press="emit('line', row.finding)">
                <span class="hidden">Show line </span><template v-if="many">{{ visible(row.finding.part) }}:</template>{{ row.line }}
              </KeyButton>
              <span v-else class="mono"><template v-if="many">{{ visible(row.finding.part) }}:</template>{{ row.line }}</span>
            </td>
            <td>
              <span v-if="!row.whole" class="muted">in a text that is too long to show here</span>
              <span v-else-if="row.credential">{{ aOf(row.credential) }}; its text is not shown, here or anywhere</span>
              <span v-else class="mono">{{ visible(row.before) }}<mark class="hit">{{ visible(row.hit) }}</mark>{{ visible(row.after) }}</span>
              <span v-if="!row.left" class="muted small"> changed</span>
            </td>
            <td>
              <span v-if="row.whole" class="row tight put">
                <input
                  v-model="typed[keyOf(row)]" type="text" class="mono" :placeholder="kindOf(row.finding.kind).instead" autocomplete="one-time-code" form="nowhere" spellcheck="false"
                  :aria-label="`Put in place of ${namedIn(row)}, line ${row.line}`" @keydown.enter.exact.prevent="put(row)"
                >
                <KeyButton alike small @press="put(row)">Replace <span class="hidden">{{ namedIn(row) }}</span></KeyButton>
              </span>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <p v-if="copy.count > rows.length" class="muted small card-foot">The first {{ number(rows.length) }} of {{ number(copy.count) }}. Change these and scan again to see the others.</p>
  </section>
</template>
