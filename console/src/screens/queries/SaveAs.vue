<script setup lang="ts">
// A new query of a text that was typed for another one, whose draft goes with the save.
import { ref, shallowRef } from 'vue'
import { useRouter } from 'vue-router'
import { failureOf, inLevel, type Issue, post } from '../../api'
import { useOneAtATime } from '../../changes'
import ErrorBox from '../../components/ErrorBox.vue'
import FormBox from '../../components/FormBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import { pageIn } from '../../levels'
import { changed } from '../../notices'
import { takenBack, type Told } from '../../undos'
import { type Left, refuseTyped } from './keeper'

const props = defineProps<{ level: string; left: Left }>()
const emit = defineEmits<{ cancel: [] }>()
const router = useRouter()
const to = ref('')
const failure = shallowRef<Issue | null>(null)
const { alone, making } = useOneAtATime()

const save = () => alone(async () => {
  const { level, left: { id: draft, engine, keeper, name: before } } = props
  const [its, name] = [keeper.state.text, to.value.trim()]
  failure.value = null
  if (!its || !name) return
  try {
    const saved = await keeper.saving(
      (writing) => post<{ id: string; warnings?: Issue[] } & Told>(inLevel(level, 'query', name, 'save'), { sql: its.sql, engine, after: 0, draft, ...writing }),
      () => null, // nothing is typed in it while this is open
    )
    changed(`Saved ${name} as rev 1`, takenBack(saved, undefined, async (undo) => {
      refuseTyped(level, saved.id)
      await undo()
      const isBack = await keeper.reopen(its)
      if (router.currentRoute.value.path === pageIn(level, 'queries', name)) await router.replace(pageIn(level, 'queries'))
      return `${name} is archived. The ${before} of before has ${isBack ? 'your text as its draft again' : 'the draft that was typed since'}: Queries lists it.`
    }), { warnings: saved.warnings })
    void router.push(pageIn(level, 'queries', name))
  } catch (error) {
    failure.value = failureOf(error)
  }
})
</script>

<template>
  <FormBox title="Save it under a new name" @cancel="emit('cancel')">
    <p class="muted">It becomes a new query for {{ left.engine }}, at rev 1.</p>
    <label class="stack">Its name<input v-model="to" class="line mono" type="text" maxlength="100" autocomplete="one-time-code" form="nowhere" spellcheck="false" :aria-invalid="!!failure"></label>
    <ErrorBox v-if="failure" :issue="failure" />
    <div class="row end">
      <KeyButton act="cancel" @press="emit('cancel')">Cancel</KeyButton>
      <KeyButton act="confirm" look="main" :unavailable="making ?? (to.trim() ? null : 'It needs a name')" @press="save">Save</KeyButton>
    </div>
  </FormBox>
</template>
