<script setup lang="ts">
// The text of a copy, a file at a time: as it would be copied, what the owner changed, or in a
// field to change it.
import { computed, nextTick, ref, useTemplateRef, watch } from 'vue'
import KeyButton from '../../components/KeyButton.vue'
import OwnKeys from '../../components/OwnKeys.vue'
import TypedCommand from '../../components/TypedCommand.vue'
import { many as counted, number, visible } from '../../text'
import { changedLines, Lines, LINES, placed, shownLines } from './lines'
import type { Copy, Finding } from './shapes'
import type { Promote } from './store'
import { isChanged, textOf } from './work'

const props = defineProps<{ promote: Promote; copy: Copy }>()
const { level, work, draft } = props.promote
const FEW = 12 // files that are chips; more are a list to pick from
const id = props.copy.id // the page makes this anew for another copy

const firstPart = () => (props.copy.parts.find(({ findings }) => findings) ?? props.copy.parts[0])?.name ?? ''
const picked = ref(draft.value?.id === id ? draft.value.part : firstPart())
/** The part that shows: a scan may find that a file is gone. */
const part = computed(() => props.copy.parts.find(({ name }) => name === picked.value) ?? props.copy.parts[0])
const partName = computed(() => part.value?.name ?? '')
const text = computed(() => textOf(work.value, id, partName.value))
const marks = computed(() => {
  const was = part.value?.text ?? null
  if (was === null || text.value === null) return []
  return placed(props.copy.findings.filter((finding) => finding.part === partName.value), was, text.value)
})
/** How many findings of the last scan are left in each. */
const left = computed(() => Object.fromEntries(props.copy.parts.map(({ name, text: was, findings }) => {
  if (name === partName.value && was !== null) return [name, findings - marks.value.filter((mark) => !mark).length]
  const is = textOf(work.value, id, name)
  if (!findings || was === null || is === null || is === was) return [name, findings]
  return [name, findings - placed(props.copy.findings.filter((finding) => finding.part === name), was, is).filter((mark) => !mark).length]
})))
const many = computed(() => props.copy.parts.length > 1)

const view = ref<'copy' | 'changes'>('copy')
const lines = computed(() => new Lines(text.value ?? ''))
const first = ref(0)
watch(lines, ({ count }) => { if (first.value >= count) first.value = 0 })
const shown = computed(() => shownLines(lines.value, marks.value, first.value))
const changes = computed(() => {
  const was = work.value.originals[id]?.[partName.value]
  return typeof was === 'string' && text.value !== null ? changedLines(was, text.value) : null
})
const changesLine = computed(() => {
  const { added, removed } = changes.value ?? { added: 0, removed: 0 }
  const file = many.value ? ` in ${visible(partName.value)}` : ''
  if (!added && !removed) return `The same text as the original${file}.`
  return `${counted(added, 'line')} added, ${removed} removed${file}. What was removed is the original in ${visible(level)}.`
})

const editing = computed(() => draft.value?.id === id && draft.value.part === partName.value)
const box = useTemplateRef('box')
const editButton = useTemplateRef('editButton')
const page = useTemplateRef('page')
async function edit(): Promise<void> {
  props.promote.edit(id, partName.value)
  view.value = 'copy'
  await nextTick()
  box.value?.focus()
}
/** What had the focus is gone with the field. */
async function back(act: () => void): Promise<void> {
  act()
  await nextTick()
  editButton.value?.focus()
}
const rows = computed(() => Math.min(26, Math.max(6, (draft.value?.typed.split('\n').length ?? 0) + 1)))

function go(to: string): void {
  if (to === partName.value) return
  props.promote.keepDraft()
  picked.value = to
  first.value = 0
}
function look(at: 'copy' | 'changes'): void {
  props.promote.keepDraft()
  view.value = at
}
/** Show a finding where it is now, or the line it was on. */
async function show(finding: Finding): Promise<void> {
  look('copy')
  go(finding.part)
  const at = props.copy.findings.filter((one) => one.part === finding.part).indexOf(finding)
  const mark = marks.value[at]
  const line = mark ? lines.value.of(mark.from) : Math.min(finding.line, lines.value.count) - 1
  if (line < first.value || line >= first.value + LINES) first.value = Math.max(0, line - LINES / 2)
  await nextTick()
  const row = page.value?.querySelector<HTMLElement>(`[data-line="${line + 1}"]`)
  row?.focus({ preventScroll: true })
  row?.scrollIntoView?.({ block: 'center' })
}
defineExpose({ show })
</script>

<template>
  <section ref="page" class="card flush" aria-label="The copy">
    <div class="card-head row apart">
      <div class="segments" role="group" aria-label="What to show">
        <KeyButton alike look="segment" :current="view === 'copy'" @press="look('copy')">The copy</KeyButton>
        <KeyButton alike look="segment" :current="view === 'changes'" @press="look('changes')">{{ isChanged(work, id) ? 'What you changed' : 'Nothing changed yet' }}</KeyButton>
      </div>
      <KeyButton v-if="!editing" ref="editButton" act="edit" small :unavailable="text === null ? 'It is too long to change here' : null" @press="edit">Edit the copy</KeyButton>
    </div>
    <div v-if="many" class="card-head" role="group" aria-label="File">
      <div v-if="copy.parts.length <= FEW" class="row tight">
        <KeyButton v-for="one in copy.parts" :key="one.name" alike look="chip" small :current="one.name === partName" @press="go(one.name)">
          <span class="mono">{{ visible(one.name) }}</span> <b v-if="left[one.name]">{{ left[one.name] }}<span class="hidden"> found</span></b>
        </KeyButton>
      </div>
      <select v-else aria-label="File" class="mono" :value="partName" @change="go(($event.target as HTMLSelectElement).value)">
        <option v-for="one in copy.parts" :key="one.name" :value="one.name">{{ visible(one.name) }}{{ left[one.name] ? ` (${left[one.name]} found)` : '' }}</option>
      </select>
    </div>
    <div v-if="text === null" class="card-foot">
      <p>
        {{ visible(partName) }} has {{ number(part?.length ?? 0) }} characters: too many to show here. It is scanned and copied all the same.
        Change it in a terminal: <TypedCommand :command="`--tenant ${level} tenant promote ${id} --replace OLD=NEW`" />
      </p>
    </div>
    <!-- its Ctrl+Enter keeps the text, before the page’s copies anything -->
    <OwnKeys v-else-if="editing && draft">
      <div class="card-foot stack">
        <textarea ref="box" v-model="draft.typed" class="mono" :rows="rows" spellcheck="false" autocomplete="one-time-code" form="nowhere" autocapitalize="none" autocorrect="off" :aria-label="many ? `The copy of ${visible(partName)}` : 'The copy'" />
        <div class="row">
          <span class="grow muted small">
            <template v-if="draft.typed.includes(', covered›')">Where it says ‹…, covered›, the original holds a credential. toft never sends it to this page. Put something else there.</template>
            <template v-else>This changes the copy only. The original stays as it is.</template>
          </span>
          <KeyButton act="cancel" @press="back(promote.cancelDraft)">Cancel</KeyButton>
          <KeyButton act="doIt" look="main" @press="back(() => promote.keepDraft(false))">Keep the change</KeyButton>
        </div>
      </div>
    </OwnKeys>
    <div v-else-if="view === 'copy'" class="code-lines" role="region" aria-label="The copy, line by line" tabindex="0">
      <div v-for="line in shown" :key="line.number" class="code-line" :class="{ found: line.pieces.some(({ hit }) => hit) }" :data-line="line.number" tabindex="-1">
        <span class="code-number">{{ line.number }}</span>
        <span><template v-for="(piece, at) in line.pieces" :key="at"><mark v-if="piece.hit" class="hit">{{ piece.text }}</mark><template v-else>{{ piece.text }}</template></template></span>
      </div>
      <p v-if="!shown.length" class="muted card-foot">It is empty.</p>
    </div>
    <template v-else>
      <p class="muted small card-foot">{{ changesLine }}</p>
      <div v-if="changes?.lines.length" class="code-lines" role="region" aria-label="The lines you changed" tabindex="0">
        <div v-for="(line, at) in changes.lines" :key="at" class="code-line" :class="line.sign === '+' ? 'is-added' : 'is-removed'">
          <span class="code-number">{{ line.number }}</span>
          <span><span aria-hidden="true">{{ line.sign === '+' ? '+ ' : '− ' }}</span><span class="hidden">{{ line.sign === '+' ? 'added: ' : 'removed: ' }}</span>{{ line.text }}</span>
        </div>
      </div>
      <p v-if="changes && changes.added + changes.removed > changes.lines.length" class="muted small card-foot">The first {{ number(changes.lines.length) }} lines of them.</p>
    </template>
    <div v-if="view === 'copy' && !editing && lines.count > LINES" class="card-foot row">
      <span class="muted small">Lines {{ number(first + 1) }} to {{ number(Math.min(first + LINES, lines.count)) }} of {{ number(lines.count) }}</span>
      <KeyButton alike small :unavailable="first ? null : 'These are the first'" @press="first = Math.max(0, first - LINES)">Earlier lines</KeyButton>
      <KeyButton alike small :unavailable="first + LINES < lines.count ? null : 'These are the last'" @press="first += LINES">Later lines</KeyButton>
    </div>
  </section>
</template>
