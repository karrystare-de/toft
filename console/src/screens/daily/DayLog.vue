<script setup lang="ts">
// The log of a day: a document, written and kept as on its own page, and beside it what the day
// has. Above it, today, the lines of the last log that can be carried over.
import { computed, nextTick, ref, useTemplateRef } from 'vue'
import { RouterLink } from 'vue-router'
import { inLevel, post } from '../../api'
import { useOneAtATime } from '../../changes'
import ErrorBox from '../../components/ErrorBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import StatusPill from '../../components/StatusPill.vue'
import { shortDay } from '../../days'
import { focusIfLost } from '../../focus'
import { labelOf, pageIn } from '../../levels'
import { attempt, changed, tell } from '../../notices'
import { visible } from '../../text'
import ApartBox from '../documents/ApartBox.vue'
import EditorBox from '../documents/EditorBox.vue'
import { useFollow } from '../documents/follow'
import { wasMadeNow } from '../documents/fresh'
import { useDocument } from '../documents/open'
import SaveLine from '../documents/SaveLine.vue'
import SaveVersion from '../documents/SaveVersion.vue'
import UnkeptBox from '../documents/UnkeptBox.vue'
import { many } from '../tasks/tasks'
import CarryBox from './CarryBox.vue'
import DueToday from './DueToday.vue'
import LinkedFrom from './LinkedFrom.vue'
import RunningJobs from './RunningJobs.vue'
import type { Carried, Day, TakenBack } from './shapes'

/** `look` asks what the day is now; `failing`: the page shows a failure of that already. */
const props = defineProps<{ level: string; id: string; day: Day; look: () => Promise<void>; failing: boolean }>()
const first = wasMadeNow(props.id)
let rewrites = 0 // the changes made here, now, that give it another text
let own: number | undefined // the edit of the last one
const { document, keeper, elsewhere, failure, now, title, gone, fixed, letGo } =
  useDocument({
    level: props.level, id: props.id,
    isMine: (edit) => rewrites > 0 || (edit !== undefined && edit === own),
    hasCarried: (edit) => own !== undefined && edit < own,
  })
const follow = useFollow({
  level: () => props.level, id: () => props.id,
  goTo: (heading) => { if (heading) editorBox.value?.goTo(heading); else tell('It is a link to this log itself.') },
})
const isToday = computed(() => props.day.day === props.day.today)

// -- the lines of the last log
const offer = computed(() => (fixed.value ? null : props.day.offer))
const again = ref(false) // it was answered, and the reader looks at what was left
const from = computed(() => (offer.value ? shortDay(offer.value.day, props.day.today) : ''))
const { alone, making } = useOneAtATime()
const stopped = computed(() => making.value ?? (keeper.value?.state.apart ? 'Say first which of the two texts goes on' : null))
const editorBox = useTemplateRef('editorBox')
const showButton = useTemplateRef('showButton')

async function rewriting<T>(make: () => Promise<T>): Promise<T> {
  rewrites += 1
  try {
    return await make()
  } finally {
    rewrites -= 1
  }
}
const see = () => Promise.all([props.look(), now()])
/** The box, and the button that was pressed in it, may be gone: go on where the reader was led to. */
async function goOn(): Promise<void> {
  await nextTick()
  focusIfLost(showButton.value ?? { focus: () => editorBox.value?.focus() })
}
const carry = (lines: number[]) => alone(async () => {
  const to = offer.value
  if (!to) return
  const day = from.value
  await keeper.value?.again().catch(() => {}) // so that the lines go into the text as it is typed
  await rewriting(async () => {
    let said: Carried | undefined
    if (await attempt(async () => (said = await post<Carried>(inLevel(props.level, 'daily', 'carry'), { lines, of: to.of }))) && said) {
      const { carried, edit, undo } = said
      own = edit
      again.value = false
      changed(
        `Carried ${many(carried, 'line')} over into today’s log. The log of ${day} stays as it is (docs.daily_carry).`,
        undo ? () => rewriting(() => takeBack(undo).finally(see)) : undefined,
      )
    }
    await see()
  })
  await goOn()
})
async function takeBack(run: string): Promise<void> {
  own = (await post<TakenBack>(inLevel(props.level, 'changes', run, 'undo'))).edit
}
async function leave(): Promise<void> {
  if (again.value) {
    again.value = false
    return await goOn()
  }
  await alone(async () => {
    const day = from.value
    if (await attempt(() => post(inLevel(props.level, 'daily', 'carry'), { leave: true }))) tell(`Left on the log of ${day}: nothing was carried over.`)
    await props.look()
    await goOn()
  })
}
</script>

<template>
  <ErrorBox v-if="failure && !failing && keeper?.state.phase !== 'failing'" :issue="failure" />
  <CarryBox v-if="offer && (!offer.answered || again)" :offer="offer" :from="from" :stopped="stopped" @carry="carry" @leave="leave" />
  <p v-else-if="offer" class="row small muted">
    <span>{{ many(offer.lines.length + offer.more, 'unticked line') }} of the log of {{ from }} {{ offer.lines.length + offer.more === 1 ? 'was' : 'were' }} left there.</span>
    <KeyButton ref="showButton" keys="Alt+C" small @press="again = true">Look again</KeyButton>
  </p>
  <template v-if="keeper">
    <ApartBox v-if="keeper.state.apart" :keeper="keeper" :apart="keeper.state.apart" :to-text="() => editorBox?.focus()" />
    <UnkeptBox v-else-if="keeper.state.phase === 'failing'" :keeper="keeper" :title="title" kind="daily log" @dropped="letGo" />
    <div v-if="!gone || keeper.state.phase !== 'kept'" class="day-log">
      <article>
        <div v-if="document" class="row day-head">
          <span>Kind <b>{{ visible(document.kind) }}</b></span>
          <span>Level <b>{{ visible(labelOf(level)) }}</b></span>
          <StatusPill v-if="document.status !== 'active'" :status="document.status" />
          <SaveLine :keeper="keeper" :document="document" :read-only="!!fixed" :elsewhere="elsewhere" />
          <span class="row document-acts">
            <RouterLink :to="pageIn(level, 'documents', id)">Open as a document</RouterLink>
            <SaveVersion :keeper="keeper" :fixed="fixed" @saved="now" />
          </span>
        </div>
        <EditorBox ref="editorBox" :key="keeper.writer" :keeper="keeper" :title="title" :read-only="!!fixed || !!gone" :first="first" @follow="follow" />
      </article>
      <aside :aria-label="isToday ? 'Today' : 'This day'">
        <template v-if="isToday">
          <DueToday :level="level" :today="day.today" />
          <RunningJobs :level="level" />
        </template>
        <LinkedFrom :id="id" :level="level" :latest="keeper.state.latest" />
      </aside>
    </div>
  </template>
  <p v-else-if="!failure" class="muted">Asking for the log…</p>
</template>
