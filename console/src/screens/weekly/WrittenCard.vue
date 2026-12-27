<script setup lang="ts">
// The documents that were made or changed in the week, and its daily logs. One that toft changed by
// itself, as a link in it followed a new title, is none of them.
import { computed, useTemplateRef } from 'vue'
import { RouterLink } from 'vue-router'
import { stripDay } from '../../days'
import { pageIn } from '../../levels'
import { asItIs } from '../../looking'
import { visible } from '../../text'
import { startedAt, wholeMoment } from '../../time'
import { openIn } from '../artifacts/address'
import { many } from '../tasks/tasks'
import PartCard from '../today/PartCard.vue'
import type { Written } from './shapes'
import type { Part } from './week'
import WeekRows from './WeekRows.vue'

const props = defineProps<{ level: string; part: Part<'written'> }>()
const logs = computed(() => props.part.is?.logs ?? [])
type Document = Written['documents'][number]
const how = ({ new: isNew, versions, draft }: Document) =>
  [isNew ? 'new' : versions ? many(versions, 'version') : '', draft ? 'a draft' : ''].filter(Boolean).join(', ')
const card = useTemplateRef('card')
defineExpose({ box: () => card.value?.box })
</script>

<template>
  <PartCard ref="card" :part="part" title="What was written" rows="written">
    <WeekRows v-if="part.is" :rows="part.is.documents" name="written" :total="part.is.total">
      <template #default="{ row: one }">
        <div :key="one.id" class="week-row" :data-row="one.id">
          <div class="grow">
            <RouterLink class="plain strong" :to="openIn(level, { id: one.id, type: 'document', kind: one.kind })">{{ visible(one.title) }}</RouterLink>
            <div class="muted small">{{ [visible(one.kind), how(one), one.status === 'archived' ? 'archived' : ''].filter(Boolean).join(' · ') }}</div>
          </div>
          <span class="muted small" :title="wholeMoment(one.written)">{{ startedAt(one.written) }}</span>
        </div>
      </template>
      <template #cut="{ many: more }">And <RouterLink :to="asItIs(pageIn(level, 'knowledge'))">{{ more }} more in the knowledge base</RouterLink>.</template>
    </WeekRows>
    <p v-if="!part.is?.total && part.whole" class="muted">No document was made or changed in this week.</p>
    <p v-if="logs.length" class="small">{{ many(logs.length, 'daily log') }}: <template v-for="(log, at) in logs" :key="log.day">{{ at ? ', ' : '' }}<RouterLink :to="pageIn(level, 'daily', log.day)">{{ stripDay(log.day) }}</RouterLink></template>.</p>
  </PartCard>
</template>
