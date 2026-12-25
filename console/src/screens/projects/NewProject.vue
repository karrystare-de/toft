<script setup lang="ts">
// The form of a new project, made of its config's typed params. It stays until the project is made:
// what was typed is still there when toft refuses it.
import { computed, onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import { useRouter } from 'vue-router'
import { failureOf, get, inLevel, type Issue } from '../../api'
import ErrorBox from '../../components/ErrorBox.vue'
import FormBox from '../../components/FormBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import { labelOf, pageIn } from '../../levels'
import { changed, tellFailure } from '../../notices'
import { visible } from '../../text'
import { takenBack } from '../../undos'
import type { Form, Problem, Started, Values } from '../search/form'
import { useLeft } from '../search/left'
import RunForm from '../search/RunForm.vue'
import { follow, failureIn } from '../search/started'
import type { Place } from './shapes'
import { KINDS, MADE_WITH, placeOf } from './words'

const props = defineProps<{ level: string }>()
const emit = defineEmits<{ made: []; cancel: [] }>()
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
  now: left.now,
  keep(now: Values) { left.keep(now); values.value = now },
  drop() { left.drop(); values.value = {} },
}
const going = ref(false)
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

let gone = false
onBeforeUnmount(() => { gone = true })
async function started(id: string): Promise<void> {
  going.value = true
  errors.value = []
  place.value = null
  const { level } = props // the form may be closed meanwhile: it is made all the same
  let now: Started | undefined
  try {
    now = await follow(level, id, ({ ended }) => ended)
  } catch (error) {
    errors.value = [failureOf(error)]
  }
  going.value = false
  if (!now) return gone ? tellFailure(errors.value[0] as Issue) : undefined
  const why = failureIn(now)
  if (why) errors.value = now.errors?.length ? now.errors : [why]
  if (why) return gone ? tellFailure({ code: why.code, hint: why.hint, message: `No project was made: ${why.message}` }) : undefined
  left.drop()
  emit('made')
  const name = String(now.report?.name ?? '')
  const open = () => router.push(pageIn(level, 'projects', name))
  changed(`Made the project ${name} (storage.create).`, takenBack(now), { act: gone ? { label: 'Open it', run: open } : undefined, warnings: now.warnings })
  if (!gone) await open()
}
</script>

<template>
  <FormBox :title="`New project in ${visible(labelOf(level))}`" @cancel="emit('cancel')">
    <RunForm
      v-if="form" :level="level" :form="form" :at="['commands', 'storage.create', 'start']" :keeps="keeps" :shown="['kind', 'python', 'classification', 'purpose']" :sends="sends" :wrong-in="wrongIn"
      :waits="going" act="Create project" in-box @started="started" @cancel="emit('cancel')"
    >
      <template #command>
        <p v-if="place?.said" class="small" :class="{ 'project-bad': place.refused }" role="status">{{ visible(place.said) }}</p>
        <p class="muted small">{{ kind }} {{ MADE_WITH }}</p>
      </template>
    </RunForm>
    <p v-else-if="!errors.length" class="muted">Asking for the form…</p>
    <p v-if="going" class="muted" role="status">It is being made…</p>
    <ErrorBox v-for="(issue, at) in errors" :key="at" :issue="issue" />
    <div v-if="!form" class="row ends"><KeyButton keys="Escape" @press="emit('cancel')">Cancel</KeyButton></div>
  </FormBox>
</template>
