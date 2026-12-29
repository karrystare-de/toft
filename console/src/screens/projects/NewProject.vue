<script setup lang="ts">
// The form of a new project, made of its config's typed params. It stays until the project is made:
// what was typed is still there when toft refuses it.
import { computed, ref, shallowRef, watch } from 'vue'
import { useRouter } from 'vue-router'
import { failureOf, get, inLevel, type Issue } from '../../api'
import ErrorBox from '../../components/ErrorBox.vue'
import FormBox from '../../components/FormBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import { KEPT, type Sent } from '../../forms'
import { useOpener } from '../../keys'
import { labelOf, pageIn } from '../../levels'
import { changed, tellNotDone } from '../../notices'
import { visible } from '../../text'
import { takenBack } from '../../undos'
import type { Form, Problem, Started, Values } from '../search/form'
import { useLeft } from '../search/left'
import RunForm from '../search/RunForm.vue'
import { follow, failureIn, type Goes } from '../search/started'
import type { Place } from './shapes'
import { KINDS, MADE_WITH, placeOf } from './words'

const props = defineProps<{ level: string }>()
const emit = defineEmits<{ made: []; cancel: [] }>()
useOpener()
const router = useRouter()
const form = shallowRef<Form | null>(null)
const errors = shallowRef<Issue[]>([])
get<Form>(inLevel(props.level, 'projects', 'form'))
  .then((found) => { form.value = found })
  .catch((error: unknown) => { errors.value = [failureOf(error)] })
const left = useLeft(props.level, ['projects', 'new'])
const values = ref<Values>(left.now())
/** What is typed is kept for who opens the form again, until a project was made of it. */
const keeps = {
  at: left.at,
  now: left.now,
  keep(now: Values) { left.keep(now); values.value = now },
  drop() { left.drop(); values.value = {} },
  sent: left.sent,
}
const going = ref(false) // the form shows one that is being made
const kind = computed(() => KINDS[String(values.value.kind || 'library')] ?? '')

/** What is at its place already, or why its name is refused: asked once the name has rested. */
const RESTED = 400 // ms
const place = shallowRef<{ said: string; refused: boolean } | null>(null)
watch(() => String(values.value.scope ?? '').trim(), (scope, _, onCleanup) => {
  place.value = null
  if (!scope) return
  const asked = new AbortController()
  const rests = window.setTimeout(async () => {
    try {
      place.value = { said: placeOf(await get<Place>(inLevel(props.level, 'projects', 'place'), { scope }, asked.signal)), refused: false }
    } catch (error) {
      const { message, hint } = failureOf(error)
      if (!asked.signal.aborted && !going.value) place.value = { said: `${message}. ${hint ?? ''}`, refused: true }
    }
  }, RESTED)
  onCleanup(() => {
    clearTimeout(rests)
    asked.abort()
  })
}, { immediate: true })

const PAIRS = ['tasks', 'env', 'secrets']
const listOf = (value: unknown) => (Array.isArray(value) ? value.map(String) : [])
function wrongIn(typed: Record<string, unknown>): Problem[] {
  return PAIRS.flatMap((field) => {
    const bad = listOf(typed[field]).find((pair) => pair.indexOf('=') < 1)
    return bad === undefined ? [] : [{ field, message: 'each is a name, `=` and what it stands for', hint: field === 'secrets' ? 'For example DWH=oracle-prod.' : field === 'env' ? 'For example MODE=test.' : 'For example load=python -m fx_rates.' }]
  })
}
/** `storage.create` takes the config as one param, in JSON. */
function sends({ scope, ...config }: Record<string, unknown>): Record<string, unknown> {
  const pairs = PAIRS.filter((name) => name in config).map((name) =>
    [name, Object.fromEntries(listOf(config[name]).map((pair) => [pair.slice(0, pair.indexOf('=')), pair.slice(pair.indexOf('=') + 1)]))])
  return { scope, kind: 'project', project: JSON.stringify({ ...config, ...Object.fromEntries(pairs) }) }
}

async function starts(id: string, _: unknown, one: Sent): Promise<Goes> {
  going.value = one.isHere()
  errors.value = []
  place.value = null
  const { level } = props // the form may be closed meanwhile: it is made all the same
  const over = left.sent()
  let now: Started | undefined
  try {
    now = await follow(level, id, ({ ended }) => ended)
  } catch (error) {
    const why = failureOf(error)
    return { came: false, after: () => { refuse(one, [why], why) } }
  }
  const why = failureIn(now)
  if (why) return { came: false, after: () => { refuse(one, now.errors?.length ? now.errors : [why], why, 'No project was made') } }
  const name = String(now.report?.name ?? '')
  const [isHere, goes] = [one.isHere(), one.goes()]
  return { came: true, async after() {
    over()
    if (isHere) going.value = false
    emit('made')
    const open = () => router.push(pageIn(level, 'projects', name))
    changed(`Made the project ${name} (storage.create).`, takenBack(now), { act: goes ? undefined : { label: 'Open it', run: open }, warnings: now.warnings })
    if (goes) await open()
  } }
}
/** Why it was not made: in the form that waited for it, else in a notice. */
function refuse({ where }: Sent, all: Issue[], why: Issue, not?: string): void {
  going.value = false
  if (where === 'here') errors.value = all
  else tellNotDone({ ...why, message: why.message, hint: [why.hint, where === 'kept' ? KEPT : ''].filter(Boolean).join(' ') }, 'The project', 'made', not)
}
</script>

<template>
  <FormBox :title="`New project in ${visible(labelOf(level))}`" @cancel="emit('cancel')">
    <RunForm
      v-if="form" :level="level" :form="form" :at="['commands', 'storage.create', 'start']" :keeps="keeps" :shown="['kind', 'python', 'classification', 'purpose']" :sends="sends" :wrong-in="wrongIn"
      title="New project" does="Create project" in-box :starts="starts" @cancel="emit('cancel')"
    >
      <template #command>
        <p v-if="place?.said" class="small" :class="{ 'project-bad': place.refused }" role="status">{{ visible(place.said) }}</p>
        <p class="muted small">{{ kind }} {{ MADE_WITH }}</p>
      </template>
    </RunForm>
    <p v-else-if="!errors.length" class="muted">Asking for the form…</p>
    <p v-if="going" class="muted" role="status">It is being made…</p>
    <ErrorBox v-for="(issue, at) in errors" :key="at" :issue="issue" />
    <div v-if="!form" class="row ends"><KeyButton act="cancel" @press="emit('cancel')">Cancel</KeyButton></div>
  </FormBox>
</template>
