<script setup lang="ts">
// What a copy of something of personal's would be, over the page: its name here, what it names that
// the tenant doesn't have, and the copies there are. Nothing is copied before that is known.
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, useId, useTemplateRef } from 'vue'
import { RouterLink } from 'vue-router'
import { type Failure, failureOf, inLevel, post } from '../../api'
import { useOneAtATime } from '../../changes'
import ErrorBox from '../../components/ErrorBox.vue'
import FormBox from '../../components/FormBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import TimedWords from '../../components/TimedWords.vue'
import TypedCommand from '../../components/TypedCommand.vue'
import { labelOf } from '../../levels'
import { inWords, visible } from '../../text'
import { openIn, openNamed } from '../artifacts/address'
import { bare, type Look, revisionOf, theOne, type Theirs } from './shapes'

const props = defineProps<{
  level: string
  of: Theirs
  /** Take the copy: why there is none. */
  take: (to: string) => Promise<Failure | null>
}>()
const emit = defineEmits<{ cancel: [] }>()
const id = useId()
const here = computed(() => visible(labelOf(props.level)))
const field = useTemplateRef('field')

const to = ref(bare(props.of.name))
const typed = ref(false)
const look = shallowRef<Look | null>(null)
const failure = shallowRef<Failure | null>(null)
let left = false
onBeforeUnmount(() => { left = true })
onMounted(async () => {
  try {
    const found = await post<Look>(inLevel(props.level, 'use', 'look'), { of: props.of.id })
    if (left) return
    look.value = found
    if (typed.value) return
    to.value = found.taken ? found.free ?? '' : found.name
    await nextTick()
    if (document.activeElement === field.value) field.value?.select()
  } catch (error) {
    if (!left) failure.value = failureOf(error)
  }
})
const problem = computed(() => look.value?.problem && { code: 'COPY_REFUSED', message: `${labelOf(props.level)} would not take it: ${look.value.problem}` })

const { alone, making } = useOneAtATime()
const copying = ref(false)
const copy = () => alone(async () => {
  failure.value = null
  copying.value = true
  failure.value = await props.take(to.value.trim())
  copying.value = false
})
const cannot = computed(() => {
  if (!look.value) return failure.value ? 'What a copy would be can’t be said now' : 'What it names is being looked at'
  if (copying.value) return 'It is being copied'
  if (making.value) return making.value
  if (problem.value) return `${labelOf(props.level)} would not take it`
  return to.value.trim() ? null : 'Give it a name first'
})

const PLAIN = /^[\w.-]+$/
const command = computed(() => {
  const name = bare(props.of.name)
  const other = to.value.trim()
  const as = other === name ? '' : ` --to ${PLAIN.test(other) ? other : 'NAME'}`
  const which = PLAIN.test(name) ? `${props.of.name}${look.value?.ambiguous ? ` --type ${props.of.type}` : ''}` : props.of.id
  return `--tenant ${props.level} use ${which}${as}`
})
/** A command that an answer gives, as it is typed for this tenant. */
const typedHere = (typed: string) => `--tenant ${props.level} ${typed.replace(/^toft /, '')}`
const missing = computed(() => look.value?.names.filter((one) => one.here !== true) ?? [])
const there = computed(() => look.value?.names.filter((one) => one.here === true) ?? [])
/** The page of one of personal's that a copy can be taken of too. */
const theirPage = ({ type, name, get }: Look['names'][number]) =>
  (get?.startsWith('toft use ') && (type === 'query' || type === 'pipeline' || type === 'preset') ? openNamed(props.level, type, `personal:${bare(name)}`) : null)
</script>

<template>
  <FormBox :title="`Use ${visible(of.name)} in ${here}`" @cancel="emit('cancel')">
    <p class="muted">
      {{ here }} gets its own {{ inWords(of.type) }}, a copy of Personal’s<template v-if="look"> (<TimedWords :text="visible(revisionOf(look.type, look.revision))" />)</template>. A change of one is no change of the other.
    </p>
    <div class="param">
      <div class="param-name"><label :for="id"><b>{{ of.type === 'document' ? 'Its title here' : 'Its name here' }}</b></label></div>
      <div class="param-value">
        <input :id="id" ref="field" v-model="to" type="text" maxlength="200" autocomplete="one-time-code" form="nowhere" spellcheck="false" :aria-describedby="`${id}-help`" @input="typed = true" @focus="($event.target as HTMLInputElement).select()">
        <div :id="`${id}-help`" class="small" :class="look?.taken ? 'warn' : 'muted'">
          <template v-if="look?.taken">{{ here }} has a {{ inWords(of.type) }} named {{ visible(look.name) }} already<template v-if="look.free">: {{ visible(look.free) }} is free</template>.</template>
          <template v-else>What it is called in {{ here }}.</template>
        </div>
      </div>
    </div>
    <template v-if="look">
      <div v-if="missing.length" class="use-names">
        <b>It names what {{ here }} doesn’t have, and that does not come along:</b>
        <ul>
          <li v-for="one in missing" :key="`${one.type} ${one.name}`">
            {{ visible(theOne(one.type, one.name)) }}<template v-if="one.here === null"> <span class="muted small">(toft can’t say whether it is here)</span></template>
            <template v-if="theirPage(one)">: <RouterLink :to="theirPage(one) ?? ''">Personal has one</RouterLink> to use here first</template>
            <template v-else-if="one.get">: <TypedCommand :command="typedHere(one.get)" /></template>
          </li>
        </ul>
      </div>
      <p v-if="there.length" class="small">It names {{ visible(there.map((one) => theOne(one.type, one.name)).join(', ')) }}: from now on those of {{ here }}.</p>
      <div v-if="look.pins.length" class="use-names">
        <b>It keeps to a revision of Personal’s, and the copy runs the newest of {{ here }}’s own, which may differ:</b>
        <ul>
          <li v-for="one in look.pins" :key="`${one.type} ${one.name} ${one.revision}`">
            <TimedWords :text="visible(revisionOf(one.type, one.revision))" /> of {{ one.name ? visible(theOne(one.type, one.name)) : `a ${inWords(one.type)} that it does not name` }}.
            <span class="small">{{ visible(one.how) }}<template v-if="one.command">: <TypedCommand :command="typedHere(one.command)" /></template></span>
          </li>
        </ul>
      </div>
      <p v-for="{ note } in look.notes" :key="note" class="small">{{ visible(note) }}</p>
      <p v-if="look.earlier.length" class="small">
        {{ here }} has {{ look.earlier.length === 1 ? 'a copy' : `${look.earlier.length} copies` }} of it already, which this one does not change:
        <template v-for="(one, at) in look.earlier" :key="one.id">{{ at ? ', ' : '' }}<RouterLink :to="openIn(level, { ...one, type: look.type, kind: of.kind })">{{ visible(one.name) }}</RouterLink> (<TimedWords :text="visible(revisionOf(look.type, one.revision))" />{{ one.status === 'active' ? '' : `, ${one.status}` }})</template>.
      </p>
      <ErrorBox v-if="problem" :issue="problem" />
    </template>
    <p v-else-if="!failure" class="muted" role="status">Looking at what it names…</p>
    <ErrorBox v-if="failure" :issue="failure" />
    <p class="small"><TypedCommand :command="command" /></p>
    <div class="row ends">
      <KeyButton act="cancel" @press="emit('cancel')">Cancel</KeyButton>
      <KeyButton act="confirm" look="main" :unavailable="cannot" @press="copy">Copy it into {{ here }}</KeyButton>
    </div>
  </FormBox>
</template>
