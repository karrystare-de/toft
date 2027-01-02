<script setup lang="ts">
// A new query of a text that was typed for another one, whose draft goes with the save.
import { useRouter } from 'vue-router'
import { inLevel, type Issue, post } from '../../api'
import ErrorBox from '../../components/ErrorBox.vue'
import FormBox from '../../components/FormBox.vue'
import KeptHere from '../../components/KeptHere.vue'
import KeyButton from '../../components/KeyButton.vue'
import { useForm } from '../../forms'
import { pageIn } from '../../levels'
import { changed } from '../../notices'
import { visible } from '../../text'
import { takenBack, type Told } from '../../undos'
import { type Left, refuseTyped } from './keeper'

const props = defineProps<{ level: string; left: Left }>()
const emit = defineEmits<{ cancel: [] }>()
const router = useRouter()
const form = useForm({ level: props.level, form: 'query.save as', of: props.left.id, name: `another name for ${visible(props.left.name)}`, begins: () => ({ name: '' }), close: () => { emit('cancel') } })
const { now } = form

function save(): void {
  const { level, left: { id: draft, engine, keeper, name: before } } = props
  const [its, name] = [keeper.state.text, now.name.trim()]
  if (!its || !name) return
  const from = router.currentRoute.value.path
  void form.send(async () => {
    const saved = await keeper.saving(
      (writing) => post<{ id: string; warnings?: Issue[] } & Told>(inLevel(level, 'query', name, 'save'), { sql: its.sql, engine, after: 0, draft, ...writing }),
      () => null, // nothing is typed in it while this is open
    )
    changed(`Saved ${name} as rev 1`, takenBack(level, saved, undefined, async (undo) => {
      refuseTyped(level, saved.id)
      await undo()
      const isBack = await keeper.reopen(its)
      if (router.currentRoute.value.path === pageIn(level, 'queries', name)) await router.replace(pageIn(level, 'queries'))
      return `${name} is archived. The ${before} of before has ${isBack ? 'your text as its draft again' : 'the draft that was typed since'}: Queries lists it.`
    }), { warnings: saved.warnings })
    // this form is gone with the text that it saved
    if (router.currentRoute.value.path === from) void router.push(pageIn(level, 'queries', name))
    return true
  }, { what: visible(name), done: 'saved' })
}
</script>

<template>
  <FormBox title="Save it under a new name" @cancel="emit('cancel')">
    <p class="muted">It becomes a new query for {{ left.engine }}, at rev 1.</p>
    <KeptHere :form="form" />
    <label class="stack">Its name<input v-model="now.name" class="line mono" type="text" maxlength="100" autocomplete="one-time-code" form="nowhere" spellcheck="false" :aria-invalid="!!form.refused"></label>
    <ErrorBox v-if="form.refused" :issue="form.refused" />
    <div class="row end">
      <KeyButton act="cancel" @press="emit('cancel')">Cancel</KeyButton>
      <KeyButton act="confirm" look="main" :unavailable="form.going ? 'It is being saved' : now.name.trim() ? null : 'It needs a name'" @press="save">Save</KeyButton>
    </div>
  </FormBox>
</template>
