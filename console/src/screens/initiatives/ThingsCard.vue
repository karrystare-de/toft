<script setup lang="ts">
// What belongs to an initiative besides its tasks, by what it is, and a line that links more.
import { computed, nextTick, ref, shallowRef, useTemplateRef } from 'vue'
import { RouterLink } from 'vue-router'
import KeyButton from '../../components/KeyButton.vue'
import LevelDot from '../../components/LevelDot.vue'
import StatusPill from '../../components/StatusPill.vue'
import { followLost } from '../../focus'
import { pageIn } from '../../levels'
import { visible } from '../../text'
import { startedAt, wholeMoment } from '../../time'
import { openIn } from '../artifacts/address'
import { isPersonals, many } from '../tasks/tasks'
import { aboutThing, byKind, type Thing, nameOf, type Whole } from './initiatives'
import PickOne from './PickOne.vue'

const props = defineProps<{
  level: string; one: Whole
  /** Why nothing of it can be changed here. */
  fixed: string | null
  making: string | null
  link: (thing: { id: string; name: string }) => Promise<boolean>
  unlink: (thing: { id: string }) => Promise<boolean>
}>()
const kinds = computed(() => byKind(props.one.things))
const line = computed(() => [[props.one.things.length, 'thing'], [props.one.runs.length, 'run']].filter(([n]) => n).map(([n, what]) => many(Number(n), String(what))).join(', '))
const runAt = (id: string) => (id.startsWith('personal:') ? pageIn('personal', 'runs', id.slice(9)) : pageIn(props.level, 'runs', id))

const adding = ref(false)
const addButton = useTemplateRef('addButton')
async function close(): Promise<void> {
  adding.value = false
  await nextTick()
  addButton.value?.focus()
}
async function add(thing: { id: string; name: string }): Promise<void> {
  if (await props.link(thing)) await close()
}
const box = useTemplateRef('box')
const going = shallowRef<string | null>(null)
async function drop(id: string): Promise<void> {
  going.value = id
  await props.unlink({ id })
  going.value = null
}
followLost(() => props.one, () => box.value) // the button goes with its line
const openThing = (thing: Thing) => openIn(props.level, thing)
</script>

<template>
  <section ref="box" class="card" tabindex="-1" aria-label="What belongs to it" data-own-del>
    <div class="row">
      <h2>What belongs to it</h2><span class="muted grow">{{ line }}</span>
      <KeyButton v-if="!adding" ref="addButton" act="addLink" small :unavailable="fixed" @press="adding = true">Link something</KeyButton>
    </div>
    <PickOne v-if="adding" :level="level" :making="making" label="Part of its name" act="Link" none="Pick what belongs to it" without="initiative" @pick="add" @cancel="close" />
    <div v-if="!one.things.length && !one.runs.length && !adding" class="empty">
      <b>Nothing is linked to it yet.</b>
      <span>{{ fixed ? 'What belongs to it shows here, by type.' : 'Link what you have already: a document, a project, a lake table. A new task goes under Next.' }}</span>
    </div>
    <div v-if="kinds.length" class="kinds">
      <div v-for="kind in kinds" :key="kind.name" class="linked-kind" role="group" :aria-label="kind.name">
        <span class="choices-name bare">{{ kind.name }} · {{ kind.things.length }}</span>
        <div v-for="thing in kind.things" :key="thing.id" class="belongs">
          <span class="grow">
            <RouterLink :to="openThing(thing)">{{ nameOf(thing) }}</RouterLink>
            <template v-if="isPersonals(thing) && !isPersonals(one)">{{ ' ' }}<LevelDot personal read-only /></template>
            {{ ' ' }}<span class="muted small">{{ aboutThing(thing) }}</span>
          </span>
          <KeyButton v-if="!fixed" alike look="bare" :label="`Take ${nameOf(thing)} out of this initiative`" :unavailable="going ? 'It is being taken out' : null" @press="drop(thing.id)">×</KeyButton>
        </div>
      </div>
    </div>
    <div v-if="one.runs.length" class="stack part" role="group" aria-label="Runs">
      <span class="choices-name bare">Runs · {{ one.runs.length }}</span>
      <div class="scroll">
        <table class="linked-runs">
          <thead><tr><th scope="col">Status</th><th scope="col">Operation</th><th scope="col">Started</th><th scope="col"><span class="hidden">Take out</span></th></tr></thead>
          <tbody>
            <tr v-for="run in one.runs" :key="run.run_id">
              <td><StatusPill v-if="run.operation" :status="run.status" /><span v-else class="muted">{{ run.status === 'unread' ? 'history can’t be read' : 'not in history' }}</span></td>
              <td>
                <RouterLink v-if="run.operation" class="mono" :to="runAt(run.run_id)">{{ visible(run.operation) }}</RouterLink>
                <span v-else class="mono">{{ run.run_id }}</span>{{ ' ' }}<span class="muted">{{ visible(run.about ?? '') }}</span>
              </td>
              <td :title="wholeMoment(run.started_at)">{{ startedAt(run.started_at) }}</td>
              <td><KeyButton v-if="!fixed" alike look="bare" :label="`Take the run ${visible(run.operation ?? run.run_id)} out of this initiative`" :unavailable="going ? 'It is being taken out' : null" @press="drop(`run:${run.run_id}`)">×</KeyButton></td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
    <p v-if="one.linked_otherwise" class="muted small">
      {{ many(one.linked_otherwise, 'other link') }} of it say{{ one.linked_otherwise === 1 ? 's' : '' }} something else.
      <RouterLink :to="pageIn(level, 'artifacts', one.id)">See them in Artifacts</RouterLink>
    </p>
  </section>
</template>
