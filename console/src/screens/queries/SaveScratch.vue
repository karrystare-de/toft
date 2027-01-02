<script setup lang="ts">
// "Save as query": a name for a statement of the Scratch page, which stays there too.
import { computed } from 'vue'
import { useRouter } from 'vue-router'
import { inLevel, type Issue, post } from '../../api'
import ErrorBox from '../../components/ErrorBox.vue'
import FormBox from '../../components/FormBox.vue'
import KeptHere from '../../components/KeptHere.vue'
import KeyButton from '../../components/KeyButton.vue'
import { OVER_LAKES } from '../../editor/sqlwords'
import { useForm } from '../../forms'
import { pageIn } from '../../levels'
import { changed, nextAct } from '../../notices'
import { visible } from '../../text'
import { takenBack, type Told } from '../../undos'
import { refuseTyped } from './keeper'

const props = defineProps<{
  level: string
  sql: string
  engine: string
  /** What the statement is called on its page: `Statement 2`. */
  called: string
  /** Told of each that was saved. */
  saved: () => unknown
}>()
const emit = defineEmits<{ close: [] }>()
const router = useRouter()
const form = useForm({ level: props.level, form: 'scratch.save', of: props.sql, name: `a query of ${props.called}`, begins: () => ({ name: '', about: '' }), close: () => { emit('close') } })
const { now } = form
const why = computed(() => (form.going ? 'It is being saved' : now.name.trim() ? null : 'It needs a name'))

function save(): void {
  const [{ level, sql, engine, saved: told }, its, description] = [props, now.name.trim(), now.about.trim()]
  void form.send(async () => {
    const saved = await post<{ id: string; rev: number; warnings?: Issue[] } & Told>(
      inLevel(level, 'query', its, 'save'), { sql, engine, after: 0, ...(description ? { description } : {}) })
    changed(`Saved ${its} as rev ${saved.rev}`, takenBack(level, saved, undefined, async (undo) => {
      refuseTyped(level, saved.id)
      await undo()
      if (router.currentRoute.value.path === pageIn(level, 'queries', its)) await router.replace(pageIn(level, 'scratch'))
      return `${its} is archived. Its text is on the Scratch page as it was.`
    }), { warnings: saved.warnings, act: nextAct('Open it', () => router.push(pageIn(level, 'queries', its))) })
    told()
    return true
  }, { what: visible(its), done: 'saved' })
}
</script>

<template>
  <FormBox title="Save as query" @cancel="emit('close')">
    <p class="muted">{{ called }} becomes rev 1 of a query that runs on {{ engine === OVER_LAKES ? 'the lakes' : engine }}. It stays on the Scratch page too.</p>
    <KeptHere :form="form" />
    <label class="stack">Name<input v-model="now.name" class="line mono" type="text" maxlength="100" autocomplete="one-time-code" form="nowhere" spellcheck="false" placeholder="for example orders_of_today"></label>
    <label class="stack">What it answers, in a few words<input v-model="now.about" class="line" type="text" maxlength="2000" autocomplete="one-time-code" form="nowhere"></label>
    <pre class="whole what-runs" tabindex="0" aria-label="What is saved">{{ visible(sql) }}</pre>
    <ErrorBox v-if="form.refused" :issue="form.refused" />
    <div class="row end">
      <KeyButton act="cancel" @press="emit('close')">Close</KeyButton>
      <KeyButton act="doIt" look="main" :unavailable="why" @press="save">Save as query</KeyButton>
    </div>
  </FormBox>
</template>
