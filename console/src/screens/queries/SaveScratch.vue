<script setup lang="ts">
// "Save as query": a name for a statement of the Scratch page, which stays there too.
import { computed, ref, shallowRef } from 'vue'
import { useRouter } from 'vue-router'
import { failureOf, inLevel, type Issue, post } from '../../api'
import { useOneAtATime } from '../../changes'
import ErrorBox from '../../components/ErrorBox.vue'
import FormBox from '../../components/FormBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import { pageIn } from '../../levels'
import { changed } from '../../notices'
import { visible } from '../../text'
import { takenBack, type Told } from '../../undos'
import { refuseTyped } from './keeper'

const props = defineProps<{
  level: string
  sql: string
  engine: string
  /** What the statement is called on its page: `Statement 2`. */
  called: string
}>()
const emit = defineEmits<{ close: []; saved: [] }>()
const router = useRouter()
const name = ref('')
const about = ref('')
const failure = shallowRef<Issue | null>(null)
const { alone, making } = useOneAtATime()
const why = computed(() => making.value ?? (name.value.trim() ? null : 'It needs a name'))

const save = () => alone(async () => {
  const [{ level, sql, engine }, its, description] = [props, name.value.trim(), about.value.trim()]
  failure.value = null
  try {
    const saved = await post<{ id: string; rev: number; warnings?: Issue[] } & Told>(
      inLevel(level, 'query', its, 'save'), { sql, engine, after: 0, ...(description ? { description } : {}) })
    changed(`Saved ${its} as rev ${saved.rev}`, takenBack(saved, undefined, async (undo) => {
      refuseTyped(level, saved.id)
      await undo()
      if (router.currentRoute.value.path === pageIn(level, 'queries', its)) await router.replace(pageIn(level, 'scratch'))
      return `${its} is archived. Its text is on the Scratch page as it was.`
    }), { warnings: saved.warnings, act: { label: 'Open it', run: () => router.push(pageIn(level, 'queries', its)) } })
    emit('saved')
  } catch (error) {
    failure.value = failureOf(error)
  }
})
</script>

<template>
  <FormBox title="Save as query" @cancel="emit('close')">
    <p class="muted">{{ called }} becomes rev 1 of a query that runs on {{ engine }}. It stays on the Scratch page too.</p>
    <label class="stack">Name<input v-model="name" class="line mono" type="text" maxlength="100" autocomplete="one-time-code" form="nowhere" spellcheck="false" placeholder="for example orders_of_today"></label>
    <label class="stack">What it answers, in a few words<input v-model="about" class="line" type="text" maxlength="2000" autocomplete="one-time-code" form="nowhere"></label>
    <pre class="whole what-runs" tabindex="0" aria-label="What is saved">{{ visible(sql) }}</pre>
    <ErrorBox v-if="failure" :issue="failure" />
    <div class="row end">
      <KeyButton act="cancel" @press="emit('close')">Close</KeyButton>
      <KeyButton act="doIt" look="main" :unavailable="why" @press="save">Save as query</KeyButton>
    </div>
  </FormBox>
</template>
