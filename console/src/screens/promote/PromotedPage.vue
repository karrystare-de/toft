<script setup lang="ts">
// What a promote made in Personal, and what of it is still to be copied when it stopped half way.
import { RouterLink, useRouter } from 'vue-router'
import ErrorBox from '../../components/ErrorBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import LevelDot from '../../components/LevelDot.vue'
import WarningList from '../../components/WarningList.vue'
import { pageIn } from '../../levels'
import { asItIs } from '../../looking'
import { many as counted, visible } from '../../text'
import { openIn } from '../artifacts/address'
import type { Done } from './store'
import { isTitle, typeOf } from './words'

const props = defineProps<{ level: string; done: Done; left: number }>()
const emit = defineEmits<{ more: []; rest: [] }>()
const router = useRouter()
const name = visible(props.level)
const openRun = () => { if (props.done.runId) void router.push(pageIn(props.level, 'runs', props.done.runId)) }
const idOf = (copy: string) => copy.replace(/^personal:/, '')
</script>

<template>
  <section class="page">
    <div class="crumbs"><RouterLink :to="pageIn(level, 'promote')">Promote</RouterLink><span>›</span><span>Done</span></div>
    <h1>Promoted {{ counted(done.rows.length, 'thing') }} to Personal</h1>
    <div class="card verdict is-clean">
      <span class="pill">done</span>
      <span class="grow" role="status">
        <b>{{ counted(done.rows.length, 'copy', 'copies') }} made in Personal.</b> They have new ids, don’t link back
        here and don’t name {{ name }}. The originals stay as they were. To take a copy back, archive it in Personal.
      </span>
      <KeyButton act="openRun" small @press="openRun">Open the run</KeyButton>
    </div>
    <ErrorBox v-if="done.failure" :issue="done.failure">
      <KeyButton v-if="left" act="scan" look="main" @press="emit('rest')">Scan the {{ left === 1 ? 'other one' : `other ${left}` }} again</KeyButton>
    </ErrorBox>
    <WarningList :warnings="done.warnings" />
    <div class="scroll">
      <table class="promoted" aria-label="What was copied">
        <thead><tr><th scope="col">In Personal</th><th scope="col">Type</th><th scope="col">New id</th><th scope="col">Copied from, in {{ name }}</th></tr></thead>
        <tbody>
          <tr v-for="row in done.rows" :key="row.copy">
            <td>
              <span class="named">
                <LevelDot personal said />
                <RouterLink :class="{ mono: !isTitle(row.type) }" :to="openIn(level, { ...row, id: row.copy, status: 'active' })">personal:{{ visible(row.name) }}</RouterLink>
              </span>
            </td>
            <td>{{ visible(typeOf(row)) }}</td>
            <td class="mono">{{ idOf(row.copy) }}</td>
            <td><RouterLink :class="{ mono: !isTitle(row.type) }" :to="openIn(level, { ...row, name: row.original, status: 'active' })">{{ visible(row.original) }}</RouterLink></td>
          </tr>
        </tbody>
      </table>
    </div>
    <p class="muted small">
      Only {{ name }}’s run history says that these were promoted, and shows this list. Personal’s says that
      they were created, and nothing about where from.
    </p>
    <div class="row">
      <KeyButton act="add" @press="emit('more')">Promote something else</KeyButton>
      <RouterLink class="button" :to="asItIs(pageIn('personal', 'artifacts'))">Go to Personal</RouterLink>
    </div>
  </section>
</template>
