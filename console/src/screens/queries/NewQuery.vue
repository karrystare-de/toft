<script setup lang="ts">
// A new query: its name, its engine and its first text. What was typed is kept as the draft of the
// level's new query until it is saved or discarded, also when the form is closed.
import { computed, nextTick, onBeforeUnmount, ref, type ShallowRef, shallowRef, useTemplateRef, watch } from 'vue'
import { useRouter } from 'vue-router'
import { failureOf, get, inLevel, type Issue, post } from '../../api'
import { useOneAtATime } from '../../changes'
import ErrorBox from '../../components/ErrorBox.vue'
import FormBox from '../../components/FormBox.vue'
import KeptBox from '../../components/KeptBox.vue'
import KeptHere from '../../components/KeptHere.vue'
import KeptLine from '../../components/KeptLine.vue'
import KeyButton from '../../components/KeyButton.vue'
import SqlEditor from '../../components/SqlEditor.vue'
import TypedCommand from '../../components/TypedCommand.vue'
import { useDrafted } from '../../forms'
import { pageIn } from '../../levels'
import { changed, nextAct } from '../../notices'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import { inPage, takenBack, type Told } from '../../undos'
import { NEW, newOf, type NewText, refuseTyped } from './keeper'
import { ENGINES, type Typed } from './shapes'

const props = defineProps<{ level: string }>()
const emit = defineEmits<{ cancel: []; done: [name: string] }>()
const router = useRouter()
const keeper = newOf(props.level)
keeper.shows('a new query')
onBeforeUnmount(() => keeper.leave())

const BLANK: NewText = { name: '', engine: ENGINES[0], description: '', sql: '' }
const text = ref<NewText>({ ...BLANK, ...keeper.state.text })
const isAs = (one: NewText, other: NewText) => (Object.keys(BLANK) as (keyof NewText)[]).every((key) => one[key] === other[key])
const isBlank = ({ name, description, sql }: NewText) => !`${name}${description}${sql}`.trim()
watch(text, (now) => { if (!isAs(now, keeper.state.text ?? BLANK)) keeper.typed({ ...now }, isBlank(now)) }, { deep: true, flush: 'sync' })
// the one there is comes a moment after the form, or in place of this one
watch(() => keeper.state.text, (now) => { if (now && !isAs(now, text.value)) text.value = { ...now } })
const { failure: unread }: { failure: ShallowRef<Issue | null> } = usePoll<{ typed: Typed }>({
  ask: (signal) => get(inLevel(props.level, 'queries', NEW, 'typed'), {}, signal),
  got: ({ typed }) => { keeper.seen(typed) },
  // what is typed elsewhere meanwhile shows only where one of two is to be chosen
  every: (): number | null => (unread.value || keeper.state.other ? 10_000 : null),
  key: () => !!keeper.state.other,
  own: 'failure',
})

const failure = shallowRef<Issue | null>(null)
const { alone, making } = useOneAtATime()
const box = useTemplateRef('box')
/** The next one begins empty while this is saved. */
const send = useDrafted<NewText>({
  level: props.level, form: 'a new query', first: () => box.value?.querySelector<HTMLElement>('input'), close: () => undefined,
  text: () => keeper.state.text, type: (now) => { text.value = { ...BLANK, ...now } },
})
const why = computed(() => (send.going ? 'It is being saved' : making.value) ?? (!text.value.name.trim() ? 'It needs a name' : !text.value.sql.trim() ? 'It needs its SQL' : null))

async function save(): Promise<void> {
  const { level } = props
  const its = { ...text.value }
  const [name, description] = [its.name.trim(), its.description.trim()]
  failure.value = null
  const isWaited = await send.send(async (one) => {
    const saved = await keeper.saving(
      (writing) => post<{ id: string; rev: number; warnings?: Issue[] } & Told>(
        inLevel(level, 'query', name, 'save'), { sql: its.sql, engine: its.engine, after: 0, draft: NEW, ...writing, ...(description ? { description } : {}) },
      ),
      (_, since) => since, // what was typed while the save was under way is another text: it stays
    )
    changed(`Saved ${name} as rev ${saved.rev}`, takenBack(level, saved, undefined, async (undo) => {
      refuseTyped(level, saved.id)
      await undo()
      const isBack = await keeper.reopen(its)
      if (router.currentRoute.value.path === pageIn(level, 'queries', name)) await router.replace(pageIn(level, 'queries'))
      return `${name} is archived. New query has what you typed${isBack ? '' : ' since'}.`
    }), { warnings: saved.warnings, act: one.goes() ? undefined : nextAct('Open it', () => router.push(pageIn(level, 'queries', name))) })
    return true
  }, { what: visible(name), done: 'saved' })
  if (isWaited) emit('done', name)
}
const discard = () => alone(async () => {
  failure.value = null
  try {
    const was = await keeper.discard()
    if (!was || keeper.state.text) return // another one, that was typed elsewhere, shows now
    changed('Discarded what was typed for a new query', inPage(keeper.level, 'what was typed was discarded', () => keeper.back(was, null)))
    emit('cancel')
  } catch (error) {
    failure.value = failureOf(error)
  }
})
const editor = shallowRef<InstanceType<typeof SqlEditor>>()
const toText = () => nextTick(() => { if (!document.activeElement?.closest('dialog :is(input, select, button)')) editor.value?.focus() })
</script>

<template>
  <FormBox title="New query" @cancel="emit('cancel')">
    <p class="muted">The first save keeps it as rev 1. It must be one SELECT, or WITH … SELECT.</p>
    <ErrorBox v-if="unread" :issue="unread">What you typed before for a new query can’t be read yet. It is asked for again.</ErrorBox>
    <KeptBox :keeper="keeper" what="A new query" name="a new query" @gone="toText">
      <template #default="{ text: other }"><SqlEditor :model-value="other.sql" label="The text that was typed elsewhere" :engine="other.engine" read-only /></template>
    </KeptBox>
    <KeptHere :form="send" />
    <div ref="box" class="stack">
      <label class="stack">Name<input v-model="text.name" class="line mono" type="text" maxlength="100" autocomplete="one-time-code" form="nowhere" spellcheck="false" placeholder="for example returns_by_reason"></label>
    </div>
    <label class="stack">Engine<select v-model="text.engine" aria-label="Engine"><option v-for="engine in ENGINES" :key="engine">{{ engine }}</option></select></label>
    <label class="stack">What it answers, in a few words<input v-model="text.description" class="line" type="text" maxlength="2000" autocomplete="one-time-code" form="nowhere"></label>
    <div class="stack">
      <span>Its SQL</span>
      <SqlEditor ref="editor" v-model="text.sql" label="The query's SQL" :engine="text.engine" />
      <span class="muted small">Name what changes from run to run as a bind: {{ text.engine === 'postgres' ? '%(day)s' : ':day' }}.</span>
    </div>
    <ErrorBox v-if="send.refused ?? failure" :issue="(send.refused ?? failure)!" />
    <p class="small"><TypedCommand :command="`--tenant ${level} query save ${/^[a-z0-9._-]+$/.test(text.name.trim()) ? text.name.trim() : 'NAME'} --file FILE --engine ${text.engine}`" /></p>
    <div class="row end">
      <span class="muted small grow"><template v-if="keeper.state.text">Not saved. <KeptLine :state="keeper.state">A saved revision has this text.</KeptLine></template></span>
      <KeyButton act="discard" :unavailable="making ?? (keeper.state.text ? null : 'Nothing is typed')" @press="discard">Discard it</KeyButton>
      <KeyButton act="cancel" @press="emit('cancel')">Close, and keep what I typed</KeyButton>
      <KeyButton act="keepVersion" look="main" :unavailable="why" @press="save">Save</KeyButton>
    </div>
  </FormBox>
</template>
