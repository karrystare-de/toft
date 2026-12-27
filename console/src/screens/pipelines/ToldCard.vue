<script setup lang="ts">
// How the run that is shown went: in a sentence, with why it failed and how to mend it, and what it
// wrote before that.
import { RouterLink } from 'vue-router'
import { areBelow, besidesReport } from '../../brokenrows'
import ErrorBox from '../../components/ErrorBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import StatusPill from '../../components/StatusPill.vue'
import TimedWords from '../../components/TimedWords.vue'
import WarningList from '../../components/WarningList.vue'
import { visible } from '../../text'
import { openNamed } from '../artifacts/address'
import { NEVER, type Told, versionOf } from './words'

defineProps<{
  level: string
  told: Told
  /** Whether it is known which run it is, to open it. */
  opens: boolean
  /** Whether a dry run can be made here. */
  runs: boolean
  /** How many rules rows break that this page has. */
  broken: number
}>()
const emit = defineEmits<{ open: []; more: []; rows: [] }>()
</script>

<template>
  <section class="card run-told" :class="`is-${told.status}`" aria-label="How it went">
    <div class="row">
      <span v-if="told.status === NEVER" class="pill is-quiet">not run</span>
      <StatusPill v-else :status="told.status" />
      <span class="grow" role="status">
        <b><TimedWords :text="visible(told.head)" /></b> <TimedWords :text="visible(told.text)" />{{ ' ' }}
        <template v-if="told.wrote.length">
          {{ told.wroteSaid }} <template v-for="(one, at) in told.wrote" :key="at">{{ at ? ', ' : '' }}<RouterLink class="mono" :to="openNamed(level, 'lake_table', one.table)">{{ visible(versionOf(one)) }}</RouterLink></template>.
        </template>
      </span>
      <KeyButton v-if="opens" act="openRun" small @press="emit('open')">Open the run</KeyButton>
    </div>
    <ErrorBox v-for="(issue, at) in told.errors" :key="at" :issue="besidesReport(issue)" />
    <p v-if="broken" class="small"><KeyButton alike look="link" @press="emit('rows')">{{ areBelow({ length: broken }) }}</KeyButton></p>
    <p v-if="told.rowsLost" class="small">
      Run history keeps no rows, so those that broke the rule are not here.
      <KeyButton v-if="runs" alike small @press="emit('more')">Dry run to see them</KeyButton>
    </p>
    <WarningList :warnings="told.warnings.map(besidesReport)" />
  </section>
</template>
