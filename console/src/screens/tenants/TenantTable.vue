<script setup lang="ts">
// The tenants of one group: what each is called, its dates, how many promote words it has, and
// what can be done with it here.
import { RouterLink } from 'vue-router'
import KeyButton from '../../components/KeyButton.vue'
import LevelDot from '../../components/LevelDot.vue'
import { pageIn } from '../../levels'
import { visible } from '../../text'
import { startedAt, wholeMoment } from '../../time'
import type { Tenant } from './shapes'
import { calledOf, isActive, wordsOf } from './tenants'

const props = defineProps<{ level?: string; of: string; tenants: Tenant[]; making: string | null }>()
const emit = defineEmits<{ archive: [Tenant]; back: [Tenant] }>()
const page = ({ name }: Tenant) => pageIn(props.level ?? null, 'tenants', name)
</script>

<template>
  <div class="scroll">
    <table class="tenants">
      <thead>
        <tr>
          <th scope="col">{{ of }}</th><th scope="col">Created</th><th scope="col">Archived</th>
          <th scope="col">Promote word list</th><th scope="col"><span class="hidden">What to do</span></th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="one in tenants" :key="one.name" :data-tenant="one.name">
          <td>
            <span class="named">
              <LevelDot :personal="one.personal" />
              <span>
                <RouterLink class="strong" :to="page(one)">{{ visible(calledOf(one)) }}</RouterLink>
                <span class="mono muted under"><br>{{ visible(one.name) }}</span>
              </span>
            </span>
          </td>
          <td :title="wholeMoment(one.created_at)">{{ startedAt(one.created_at) }}</td>
          <td :title="one.archived_at ? wholeMoment(one.archived_at) : undefined">{{ one.archived_at ? startedAt(one.archived_at) : 'no' }}</td>
          <td><span :class="{ lacking: !one.personal && !one.word_count }">{{ wordsOf(one) }}</span></td>
          <td>
            <div class="row tight end">
              <RouterLink class="button small" :to="page(one)" :aria-label="`Settings of ${visible(calledOf(one))}`">Settings</RouterLink>
              <template v-if="level && !one.personal">
                <KeyButton v-if="isActive(one)" alike small look="danger" :unavailable="making" @press="emit('archive', one)">
                  Archive <span class="hidden">{{ visible(calledOf(one)) }}</span>
                </KeyButton>
                <KeyButton v-else alike small :unavailable="making" @press="emit('back', one)">
                  Bring back <span class="hidden">{{ visible(calledOf(one)) }}</span>
                </KeyButton>
              </template>
            </div>
          </td>
        </tr>
      </tbody>
    </table>
  </div>
</template>
