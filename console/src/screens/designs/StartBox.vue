<script setup lang="ts">
// Starts a project from a design, over its page: what it is called and is, and which of the open
// questions become its first tasks. One whose start stopped halfway is only gone on with, or taken
// back.
import { computed, onMounted, ref, shallowRef } from 'vue'
import { RouterLink } from 'vue-router'
import { Failure, get, inLevel } from '../../api'
import { type Change, useRefused } from '../../changes'
import CheckRow from '../../components/CheckRow.vue'
import ChoiceRow from '../../components/ChoiceRow.vue'
import ErrorBox from '../../components/ErrorBox.vue'
import FormBox from '../../components/FormBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import { labelOf, pageIn } from '../../levels'
import { asItIs } from '../../looking'
import { usePoll } from '../../poll'
import { inWords, visible } from '../../text'
import { endOf } from '../artifacts/address'
import type { Link } from '../artifacts/shapes'
import type { DesignActs } from './design'
import { BUILDING, type Design, isAhead, many, PROJECT_KINDS, type ProjectMade, STAGES, STILL_OPEN } from './shapes'
import { forget, pickedFor } from './starting'

const props = defineProps<{
  level: string; design: Design; acts: DesignActs
  /** The projects that implement it by now. */
  projects: Link[]
  change: Change
  making: string | null
}>()
const emit = defineEmits<{ close: [] }>()
const picked = pickedFor(props.level, props.design.id)
const name = computed({ get: () => picked.name ?? props.design.project_name ?? '', set: (typed) => { picked.name = typed } })
const kind = computed({ get: () => picked.kind ?? props.design.project_kind ?? '', set: (one) => { picked.kind = one } })
const questions = computed(() => props.design.questions.map(({ text }) => text))
const asTasks = computed({
  get: () => questions.value.filter((text) => !picked.out.includes(text)),
  set: (texts) => { picked.out = questions.value.filter((text) => !texts.includes(text)) },
})
const moves = computed({ get: () => !picked.keep_stage, set: (on) => { picked.keep_stage = !on } })
const open = computed(() => props.design.checklist.filter((line) => !props.acts.isTicked(line)).length)
const stopped = (back: boolean) => computed(() => (props.design.unfinished_start?.back === back ? props.design.unfinished_start : null))
const [halfway, left] = [stopped(false), stopped(true)]
/** Those of personal's that are still linked to it, and picked. */
const brought = computed({
  get: () => props.design.personal.map(({ id }) => id).filter((id) => picked.bring.includes(id)),
  set: (ids) => { picked.bring = ids },
})

/** Those the design is in: what is made goes in them too. */
const initiatives = shallowRef<string[]>([])
usePoll<{ initiatives: { id: string; name: string }[] }>({
  ask: (signal) => get(inLevel(props.level, 'initiatives', 'of', props.design.id), {}, signal),
  got: (answer) => { initiatives.value = answer.initiatives.filter(({ id }) => !id.startsWith('personal:')).map((one) => `“${visible(one.name)}”`) },
  every: () => null,
})

const { refused, refuse } = useRefused()
/** Why the design as it stands here may not be what it says. */
const notRead = ref<string | null>('Reading what the design says now')
async function read(): Promise<void> {
  notRead.value = 'Reading what the design says now'
  notRead.value = await props.acts.fresh().then(() => null, () => 'What you typed last is not kept yet: see above its text why')
}
onMounted(read)

/** The one that has the name it was refused, when it is of this design: another tab made it, or a
 * call whose answer never came. */
const there = computed(() => (refused.value?.code === 'SCOPE_EXISTS' ? props.projects.find((one) => one.name === name.value.trim()) : undefined))
/** What is being done, in words. */
const busy = ref<string | null>(null)
const cannot = computed(() => {
  if (busy.value) return busy.value
  if (notRead.value ?? props.making) return notRead.value ?? props.making
  if (halfway.value) return null
  return !name.value.trim() ? 'Give the project a name first' : kind.value ? null : 'Say what kind of project it is first'
})
async function make(): Promise<void> {
  if (cannot.value) return
  busy.value = 'It is being made'
  refused.value = null
  const { id, title, edit } = props.design
  const asked = halfway.value ? { name: halfway.value.project } : {
    name: name.value.trim(), kind: kind.value, base: edit, keep_stage: picked.keep_stage,
    leave_out: props.design.questions.filter(({ text }) => picked.out.includes(text)).map(({ line }) => line),
    bring: brought.value,
  }
  // each is said with the answer, and not once the page behind this shows what there is now
  const made = (answer: ProjectMade) => {
    forget(props.level, id)
    emit('close')
    return saidOf(answer)
  }
  await props.change<ProjectMade>(['designs', id, 'start'], asked, made, (failure) => {
    busy.value = null
    void read() // it may say something else by now, or be halfway
    refuse(failure.code === 'TEXT_CHANGED' ? new Failure({ ...failure, message: failure.message, hint: SEE }) : failure, 'A project', `started from “${title}”`, `No project was started from “${title}”`)
  }, halfway.value ? [...STILL_OPEN, 'START_RESUMED'] : SAID_HERE)
  await ended()
}
/** The design still says that a start stopped halfway: ask again, and not in ten seconds. */
async function ended(): Promise<void> {
  busy.value = null
  if (props.design.unfinished_start) await props.acts.fresh().catch(() => {})
}
/** What this box says before anything is made. */
const SAID_HERE = [...STILL_OPEN, 'START_TAKEN_BACK', 'CONTEXT_PERSONAL_LEFT_OUT']
async function takeBack(): Promise<void> {
  if (!halfway.value || cannot.value) return
  busy.value = 'It is being taken back'
  refused.value = null
  const { project, run_id } = halfway.value
  const back = ({ stays }: { stays?: string[] }) => {
    emit('close')
    return `Took back what was made of the project ${visible(project)}${stays?.length ? `, but not all of it: ${stays.map(visible).join('; ')}` : ''} (docs.undo).`
  }
  await props.change(['changes', run_id, 'undo'], {}, back, (failure) => {
    void read()
    refuse(failure, `The project ${visible(project)}`, 'taken back', `The project ${visible(project)} is not taken back`)
  })
  await ended()
}
const SEE = 'The questions here are those it has now. Look at them, and make it again.'
const saidOf = ({ project, tasks, stage, stage_was }: ProjectMade) => [
  `Made the project ${project}`, tasks.length ? ` with ${many(tasks.length, 'task')}` : '',
  stage && stage !== stage_was ? `; the design is ${inWords(stage)} now` : '', ' (docs.start_project).',
].join('')
</script>

<template>
  <FormBox title="Start a project from this design" @cancel="emit('close')">
    <p v-if="halfway">Starting the project <b>{{ visible(halfway.project) }}</b> from this design stopped halfway<template v-if="halfway.made.length">, with {{ halfway.made.map(visible).join(', ') }}</template>. Go on with it, as it was asked for then; what is not as you want it, you can change once it is made. Or take back what there is.</p>
    <template v-else>
      <p v-if="left">Starting the project <b>{{ visible(left.project) }}</b> from this design stopped halfway before. What is left of it is taken back first.</p>
      <p class="muted">The project is made in {{ visible(labelOf(level)) }} and linked to “{{ visible(design.title) }}” by implements. It gets a copy of the design and of its tasks, for coding agents to read.</p>
      <label class="stack">Project name<input v-model="name" class="line mono" type="text" maxlength="200" autocomplete="one-time-code" form="nowhere" spellcheck="false"></label>
      <ChoiceRow v-model="kind" name="Kind" act="kind" chips named :choices="PROJECT_KINDS.map((one) => ({ value: one, label: one }))" />
      <CheckRow v-if="questions.length" v-model="asTasks" name="A task for each open question" act="questionsAsTasks" :choices="questions.map((text) => ({ value: text, label: text }))" />
      <p v-else-if="!notRead" class="muted">It has no open question: the project starts with no task.</p>
      <label v-if="isAhead(STAGES, design.stage, BUILDING)" class="choice ticked"><input v-model="moves" type="checkbox"><span class="choice-label">Move this design from {{ inWords(design.stage || STAGES[0]) }} to building<span v-if="open" class="muted"> · {{ many(open, 'line') }} of its checklist {{ open === 1 ? 'is' : 'are' }} still open</span></span></label>
      <CheckRow v-if="design.personal.length" v-model="brought" name="Your own, from personal" :note="`This design is linked to them. Copied into ${visible(labelOf(level))}’s project folder only if you tick it.`" act="bringOwn" :choices="design.personal.map((one) => ({ value: one.id, label: one.type === 'task' ? `${one.title} (a task)` : one.title }))" />
      <p v-if="initiatives.length" class="muted small">The project and its tasks go in {{ initiatives.join(' and ') }} too, as this design is.</p>
    </template>
    <ErrorBox v-if="refused" :issue="refused">
      <RouterLink v-if="refused.code === 'START_UNFINISHED'" :to="asItIs(pageIn(level, 'storage', 'doctor'))">Open Doctor</RouterLink>
      <p v-if="there">It implements this design already: it was made from another tab, or by a call whose answer was lost. <RouterLink :to="endOf(level, there)">Open {{ visible(there.name) }}</RouterLink></p>
    </ErrorBox>
    <div class="row ends">
      <span class="muted" :class="{ grow: busy }" role="status">{{ busy ? `${busy}. You can close this: a notice says when it is done.` : '' }}</span>
      <KeyButton v-if="halfway" alike :unavailable="cannot" @press="takeBack">Take it back</KeyButton>
      <KeyButton act="cancel" @press="emit('close')">{{ busy ? 'Close' : 'Cancel' }}</KeyButton>
      <KeyButton act="doIt" look="main" :unavailable="cannot" @press="make">{{ halfway ? 'Go on with it' : 'Create project' }}</KeyButton>
    </div>
  </FormBox>
</template>
