<script setup lang="ts">
// The log of a day: a document, written and kept as on its own page, and beside it what the day
// has. Above it, today, the lines of the last log that can be carried over.
import { computed, nextTick, ref, shallowRef, useTemplateRef } from 'vue'
import { RouterLink } from 'vue-router'
import { inLevel, post } from '../../api'
import { useOneAtATime } from '../../changes'
import ErrorBox from '../../components/ErrorBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import StatusPill from '../../components/StatusPill.vue'
import { shortDay } from '../../days'
import type { Outlined } from '../../editor/heads'
import { focusIfLost, followLost } from '../../focus'
import { focusing } from '../../focusmode'
import { useKey } from '../../keys'
import { labelOf } from '../../levels'
import { attempt, awayFrom, changed, tell } from '../../notices'
import { many, visible } from '../../text'
import { takenBack, type Told } from '../../undos'
import { openIn } from '../artifacts/address'
import { useActs } from '../documents/acts'
import ApartBox from '../documents/ApartBox.vue'
import EditorBox from '../documents/EditorBox.vue'
import FocusButton from '../documents/FocusButton.vue'
import { useFollow } from '../documents/follow'
import { wasMadeNow } from '../documents/fresh'
import { useDocument } from '../documents/open'
import OutlineBox from '../documents/OutlineBox.vue'
import SaveLine from '../documents/SaveLine.vue'
import SaveVersion from '../documents/SaveVersion.vue'
import UnkeptBox from '../documents/UnkeptBox.vue'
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
const { document, keeper, elsewhere, failure, now, title, gone, fixed, letGo, isOnItsWay, findSoon } =
  useDocument({
    level: props.level, id: props.id,
    isMine: (edit) => rewrites > 0 || acts.isRewriting() || (edit !== undefined && edit === own),
    hasCarried: (edit) => (own !== undefined && edit < own) || acts.hasPut(edit),
  })
useKey(() => (isOnItsWay.value ? 'find' : undefined), findSoon, { does: () => 'Find in the text' })
const acts = useActs({ level: () => props.level, document, keeper, now })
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
const outlined = shallowRef<Outlined | null>(null)
const showButton = useTemplateRef('showButton')
const carryBox = useTemplateRef('carryBox')
// the box, or the button to show it, goes as the lines are answered, taken back or changed, here
// or elsewhere: the focus goes on to what is there then
const onward = () => showButton.value ?? carryBox.value ?? { focus: () => editorBox.value?.focus() }
followLost(() => [offer.value?.of, offer.value?.answered, again.value], onward)
async function goOn(): Promise<void> {
  await nextTick()
  focusIfLost(onward())
}

async function rewriting<T>(make: () => Promise<T>): Promise<T> {
  rewrites += 1
  try {
    return await make()
  } finally {
    rewrites -= 1
  }
}
const see = () => Promise.all([props.look(), now()])
const carry = (lines: number[]) => alone(async () => {
  const to = offer.value
  if (!to) return
  const day = from.value
  const { level } = props
  await keeper.value?.again().catch(() => {}) // so that the lines go into the text as it is typed
  await rewriting(async () => {
    let said: (Carried & Told) | undefined
    if (await attempt(async () => (said = await post<Carried & Told>(inLevel(level, 'daily', 'carry'), { lines, of: to.of }))) && said) {
      const { carried, edit, note } = said
      own = edit
      again.value = false
      if (!carried) tell('Nothing was carried over.', { hint: note, on: awayFrom(level, 'nothing was carried over.') })
      else changed(
        `Carried ${many(carried, 'line')} over into today’s log. The log of ${day} stays as it is (docs.daily_carry).`,
        takenBack(level, said, undefined, (undo) => rewriting(async () => {
          const { edit, note } = await undo().finally(see) as unknown as TakenBack
          own = edit
          return note
        })),
      )
    }
    await see()
  })
  await goOn()
})
async function leave(): Promise<void> {
  if (again.value) {
    again.value = false
    return await goOn()
  }
  await alone(async () => {
    const [day, to, { level }] = [from.value, offer.value, props]
    if (!to) return
    if (await attempt(() => post(inLevel(level, 'daily', 'carry'), { leave: true, of: to.of }))) tell(`Left on the log of ${day}: nothing was carried over.`, { on: awayFrom(level, 'nothing was carried over.') })
    await props.look()
    await goOn()
  })
}
</script>

<template>
  <ErrorBox v-if="failure && !failing && keeper?.state.phase !== 'failing'" :issue="failure" />
  <template v-if="!focusing">
    <CarryBox v-if="offer && (!offer.answered || again)" ref="carryBox" :offer="offer" :from="from" :stopped="stopped" @carry="carry" @leave="leave" />
    <p v-else-if="offer" class="row small muted">
      <span>{{ many(offer.lines.length + offer.more, 'unticked line') }} of the log of {{ from }} {{ offer.lines.length + offer.more === 1 ? 'was' : 'were' }} left there.</span>
      <KeyButton ref="showButton" act="lookAgain" small @press="again = true">Look again</KeyButton>
    </p>
  </template>
  <template v-if="keeper">
    <ApartBox v-if="keeper.state.apart" :keeper="keeper" :apart="keeper.state.apart" :to-text="() => editorBox?.focus()" />
    <UnkeptBox v-else-if="keeper.state.phase === 'failing'" :keeper="keeper" :title="title" kind="daily log" @dropped="letGo" />
    <div v-if="!gone || keeper.state.phase !== 'kept'" class="day-log">
      <article>
        <div v-if="document" class="row day-head">
          <span v-if="!focusing">Kind <b>{{ visible(document.kind) }}</b></span>
          <span>Level <b>{{ visible(labelOf(level)) }}</b></span>
          <StatusPill v-if="document.status !== 'active'" :status="document.status" />
          <SaveLine :keeper="keeper" :document="document" :read-only="!!fixed" :why="fixed" :elsewhere="elsewhere" />
          <span class="row document-acts">
            <RouterLink v-if="!focusing" :to="openIn(level, { id, type: 'document', kind: 'daily' })">Open as a document</RouterLink>
            <SaveVersion :keeper="keeper" :fixed="fixed" @saved="now" />
            <FocusButton :text="() => editorBox" />
          </span>
        </div>
        <EditorBox ref="editorBox" :key="keeper.writer" :keeper="keeper" :title="title" :read-only="!!fixed || !!gone" :fixed="fixed" :first="first" :document="document" :kept="document?.place" :log="isToday" :back="acts.undoTask" @follow="follow" @task="acts.makeTask" @outlined="outlined = $event" />
      </article>
      <aside v-if="!focusing" :aria-label="isToday ? 'Today' : 'This day'">
        <template v-if="isToday">
          <DueToday :level="level" :today="day.today" />
          <RunningJobs :level="level" />
        </template>
        <section class="card">
          <h2>Outline</h2>
          <OutlineBox :outlined="outlined" @go="editorBox?.goToHead($event)" />
        </section>
        <LinkedFrom :id="id" :level="level" :latest="keeper.state.latest" />
      </aside>
    </div>
  </template>
  <p v-else-if="!failure" class="muted">Asking for the log… <FocusButton v-if="focusing" :text="() => null" /></p>
</template>
