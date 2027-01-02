<script setup lang="ts">
// A calendar file (.ics), brought in once and by hand. What it would add is shown first, with what is
// here already and what can't be kept as it is, and why; only what stays ticked is added. No address in
// it is opened. The file is the one that was looked at: the server refuses it when it changed since.
import { computed, onBeforeUnmount, ref, shallowRef, useTemplateRef } from 'vue'
import { type Failure, failureOf, inLevel, post } from '../../api'
import { useOneAtATime } from '../../changes'
import ErrorBox from '../../components/ErrorBox.vue'
import FormBox from '../../components/FormBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import LevelDot from '../../components/LevelDot.vue'
import { copyText } from '../../copy'
import { useDrops } from '../../drops'
import { labelOf, start } from '../../levels'
import { attempt, awayFrom, changed, tell, tellNotDone } from '../../notices'
import { many, number, visible } from '../../text'
import { takenBack, type Told } from '../../undos'
import { quoted } from '../library/command'
import GivePlace from '../library/GivePlace.vue'
import { sendFile } from '../library/sending'
import { sentence } from './changes'
import { NAMES, noTime } from './schedule'
import type { Brought } from './shapes'

const props = defineProps<{ level: string; /** Shows what there is now on the page. */ then: () => unknown }>()
const emit = defineEmits<{ done: [] }>()
type Given = { path: string } | { file: File }
const nameOf = (one: Given) => ('file' in one ? one.file.name : one.path.split(/[\\/]/).at(-1) ?? one.path)

const given = shallowRef<Given | null>(null)
const said = shallowRef<Brought | null>(null)
const refused = shallowRef<Failure | null>(null)
const onlyAhead = ref(false)
/** Those that are not to be added, by their keys. */
const out = shallowRef<ReadonlySet<string>>(new Set())
const looking = ref(0) // how many looks are on their way
let last = 0
let left = false
onBeforeUnmount(() => { left = true })

const ask = (level: string, what: Given, more: object): Promise<Brought & Told> => ('path' in what
  ? post<Brought & Told>(inLevel(level, 'schedule', 'import'), { file: what.path, ...more })
  : sendFile<Brought>(level, what.file, { name: what.file.name, ...more }, undefined, ['schedule', 'sent']).answer)
const since = () => (onlyAhead.value ? { since: 'today' } : {})
/** What `what` would add; it throws why that can't be said. Of two looks, the later one shows. */
async function look(what: Given): Promise<void> {
  const mine = ++last
  looking.value += 1
  try {
    const answer = await ask(props.level, what, { dry_run: true, ...since() })
    if (left || mine !== last) return
    const keys = new Set(answer.added.map((one) => one.key))
    out.value = given.value && nameOf(given.value) === nameOf(what) ? new Set([...out.value].filter((key) => keys.has(key))) : new Set()
    given.value = what
    said.value = answer
  } finally {
    looking.value -= 1
  }
}
async function lookAt(what: Given): Promise<void> {
  refused.value = null
  await look(what).catch((error: unknown) => {
    // it is no calendar: what is shown would be another file's
    said.value = given.value = null
    refused.value = failureOf(error)
  })
}
const takePath = async (path: string): Promise<void> => {
  refused.value = null
  await look({ path })
}
function take(files: File[], folders: string[] = []): void {
  const [file, ...more] = files
  if (!file || more.length || folders.length) refused.value = failureOf(new Error('Take one file at a time.'))
  else void lookAt({ file })
}
const box = useTemplateRef('box')
const { over } = useDrops(() => box.value, () => true, take)
function again(): void {
  if (given.value) void lookAt(given.value)
}

function tick(key: string): void {
  const now = new Set(out.value)
  if (!now.delete(key)) now.add(key)
  out.value = now
}
const adds = computed(() => (said.value?.added ?? []).filter((one) => !out.value.has(one.key)).length)
const tickAll = () => { out.value = adds.value ? new Set(said.value?.added.map((one) => one.key)) : new Set() }

const SHOWN = 100 // of a list, until its reader asks for the others
const whole = ref(false)
const some = <One>(all: readonly One[]) => (whole.value ? all : all.slice(0, SHOWN))
const isCut = computed(() => !!said.value && !whole.value && [said.value.added, said.value.here, said.value.left_out].some((all) => all.length > SHOWN))

const { alone, making } = useOneAtATime()
const cannot = computed(() => {
  if (making.value) return 'They are being added'
  if (looking.value) return 'toft reads the file'
  return !said.value ? 'Give it a file first' : adds.value ? null : 'Nothing of it is to be added'
})
const add = () => alone(async () => {
  const [what, seen, { level, then }] = [given.value, said.value?.seen, props]
  if (!what || !seen) return
  refused.value = null
  try {
    const done = await ask(level, what, { seen, ...since(), ...(out.value.size ? { leave_out: [...out.value] } : {}) })
    changed(`Added ${many(done.new, 'entry', 'entries')} from ${visible(nameOf(what))} (schedule.import).`, done.runs_made?.length ? takenBack(level, done, then) : undefined, { on: awayFrom(level, 'nothing was added to the schedule.') })
    await then()
    emit('done')
  } catch (error) {
    const why = failureOf(error)
    if (left) return tellNotDone(level, why, `What ${visible(nameOf(what))} holds`, 'added', { not: `Nothing was added from ${visible(nameOf(what))}` })
    if (why.code === 'FILE_CHANGED') await lookAt(what) // what it would add by now, below why
    refused.value ??= why
  }
})
const command = computed(() => {
  if (!given.value || !('path' in given.value)) return null
  const words = ['--tenant', props.level, 'schedule', 'import', given.value.path, ...(onlyAhead.value ? ['--since', 'today'] : []), ...(out.value.size ? ['--leave-out', [...out.value].join(',')] : [])].map(quoted)
  return words.includes(null) ? null : `${start.value?.toft ?? 'toft'} ${words.join(' ')}`
})
async function copy(): Promise<void> {
  const { value } = command
  if (value && await attempt(() => copyText(value, 'the command'))) tell('Copied the command.')
}
const level = computed(() => visible(labelOf(props.level)))
</script>

<template>
  <FormBox :title="`Import an .ics file into ${level}`" class="import-box" @cancel="emit('done')">
    <template #title><LevelDot :personal="props.level === 'personal'" /> Import an .ics file into {{ level }}</template>
    <p v-if="making" class="entry-scope import-adding" role="status">They are being added. You can close this: it goes on, and a notice says when it is done.</p>
    <div ref="box" class="stack" :class="{ 'is-over': over }">
      <p class="muted">Once, by hand. toft keeps no tie to the calendar it came from, and changes nothing there.</p>
      <GivePlace :level="props.level" of="schedule.import" one :look="takePath" @take="take" />
      <ErrorBox v-if="refused" :issue="refused" />
      <p v-if="looking && !said" class="muted" role="status">toft reads the file…</p>
      <template v-if="said && given">
        <div class="row" role="status">
          <span class="pill is-quiet">dry run</span>
          <span class="grow"><b>{{ visible(nameOf(given)) }}: {{ many(said.events, 'event') }}.</b> <span v-if="!making" class="muted">Nothing is added yet.</span></span>
        </div>
        <label class="check"><input v-model="onlyAhead" type="checkbox" @change="again">Leave out what is over<span v-if="said.earlier" class="muted"> ({{ number(said.earlier) }})</span></label>
        <section class="stack" aria-labelledby="would-add">
          <div class="row"><h3 id="would-add" class="grow">Would be added · {{ number(adds) }}<template v-if="adds < said.added.length"> of {{ number(said.added.length) }}</template></h3><KeyButton v-if="said.added.length > 1" alike small @press="tickAll">{{ adds ? 'Untick all' : 'Tick all' }}</KeyButton></div>
          <label v-for="one in some(said.added)" :key="one.key" class="event-line">
            <input type="checkbox" :checked="!out.has(one.key)" @change="tick(one.key)">
            <span><b>{{ visible(one.title) }}</b> <span class="muted">{{ NAMES[one.kind] }}</span><span v-if="one.join" class="small event-join">{{ visible(one.join) }}</span></span>
            <span>{{ one.when }}<template v-if="one.clock"> ({{ one.clock_at }} in {{ visible(one.clock) }}, which it goes by)</template><template v-if="noTime(one)">, {{ noTime(one) }}</template><template v-if="one.repeats">, {{ one.repeats }}</template><template v-if="one.changed_days">, {{ many(one.changed_days, 'day') }} of its own</template><span v-for="note in one.notes" :key="note" class="small entry-note">{{ sentence(visible(note)) }}</span></span>
          </label>
          <span v-if="!said.added.length" class="muted">Nothing new is in it.</span>
        </section>
        <section v-if="said.here.length" class="stack" aria-labelledby="here-already">
          <h3 id="here-already">Here already, left as they are · {{ number(said.here.length) }}</h3>
          <div v-for="one in some(said.here)" :key="one.id" class="event-line"><span /><span>{{ visible(one.title) }}</span><span>{{ one.when }}<template v-if="one.repeats">, {{ one.repeats }}</template><span v-if="one.file" class="small entry-note">{{ sentence(visible(one.file)) }}</span></span></div>
        </section>
        <section v-if="said.left_out.length" class="stack" aria-labelledby="left-out">
          <h3 id="left-out">Left out · {{ number(said.left_out.length) }}</h3>
          <div v-for="(one, at) in some(said.left_out)" :key="at" class="event-line"><span /><span>{{ visible(one.title) }}</span><span>{{ one.when ?? '' }}<span class="small entry-note">It {{ visible(one.why) }}.</span></span></div>
        </section>
        <div v-if="isCut"><KeyButton alike small @press="whole = true">Show every line</KeyButton></div>
        <p class="muted small">Times are turned into this computer’s time zone. Places and notes go into the description.{{ said.not_kept ? ` Not kept: ${said.not_kept}.` : '' }}</p>
      </template>
      <div v-if="command" class="row entry-command"><code class="grow">{{ visible(command) }}</code><KeyButton act="copyCall" small @press="copy">Copy as command</KeyButton></div>
    </div>
    <div class="row end">
      <KeyButton act="cancel" @press="emit('done')">{{ making ? 'Close' : 'Cancel' }}</KeyButton>
      <KeyButton act="doIt" look="main" :unavailable="cannot" @press="add">{{ said ? `Add ${many(adds, 'entry', 'entries')}` : 'Add them' }}</KeyButton>
    </div>
  </FormBox>
</template>
