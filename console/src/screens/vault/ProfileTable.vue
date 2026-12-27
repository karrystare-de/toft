<script setup lang="ts">
// The profiles of one tag: what each is, how its last test went, whether it has a secret, and what
// can be done with it here.
import { RouterLink } from 'vue-router'
import KeyButton from '../../components/KeyButton.vue'
import { visible } from '../../text'
import { wholeMoment } from '../../time'
import { held, isHeld } from './clipboard'
import type { Profile } from './shapes'
import { isTesting, pageOf } from './vault'
import { aboutOf, type Group, isProd, SECRETS, verdictOf } from './words'

/** `fixed`: why nothing in the level can be changed. */
defineProps<{ level: string; group: Group; fixed: string | null; makingOf: (name: string) => string | null }>()
const emit = defineEmits<{ test: [Profile]; copy: [Profile]; give: [Profile]; again: [Profile] }>()
</script>

<template>
  <div class="scroll">
    <table class="vault-profiles" :class="{ 'is-prod': group.tag === 'prod' }" :aria-label="`Profiles: ${visible(group.name)}`">
      <thead>
        <tr>
          <th scope="col">Profile</th><th scope="col">Last test</th><th scope="col">Secret</th>
          <th scope="col">Classification</th><th scope="col"><span class="hidden">What to do</span></th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="one in group.profiles" :key="one.id" :data-row="one.id">
          <td>
            <RouterLink class="mono strong" :to="pageOf(level, one)">{{ visible(one.name) }}</RouterLink>
            <div class="muted under">{{ visible(aboutOf(one)) }}</div>
          </td>
          <td>
            <template v-for="told in [verdictOf(one, isTesting(level, one.name))]" :key="told.pill">
              <span class="pill" :class="`is-${told.look}`">{{ told.pill }}</span>
              <div class="muted under" :title="wholeMoment(one.archived_at ?? one.last_test?.started_at ?? one.created_at)">{{ told.text }}</div>
            </template>
          </td>
          <td><span class="vault-secret" :class="SECRETS[one.secret].look">{{ SECRETS[one.secret].said }}</span></td>
          <td><span class="pill" :class="`class-${one.classification}`">{{ visible(one.classification) }}</span></td>
          <td>
            <div v-if="!fixed" class="row tight end">
              <KeyButton v-if="one.archived_at" alike small @press="emit('again', one)">Add it again<span class="hidden">: {{ visible(one.name) }}</span></KeyButton>
              <template v-else>
                <KeyButton alike small :unavailable="isTesting(level, one.name) ? 'It is being tested' : null" @press="emit('test', one)">
                  {{ isTesting(level, one.name) ? 'Testing…' : isProd(one) ? 'Test in prod…' : 'Test' }}<span class="hidden">: {{ visible(one.name) }}</span>
                </KeyButton>
                <KeyButton v-if="one.secret === 'set'" alike small :unavailable="makingOf(one.name)" @press="emit('copy', one)">
                  {{ isHeld(level, one.name) ? `Copied: ${held?.left} s` : 'Copy secret' }}<span class="hidden"> of {{ visible(one.name) }}, without showing it</span>
                </KeyButton>
                <KeyButton v-else-if="one.secret === 'not_set' || one.secret === 'gone'" alike small @press="emit('give', one)">Give it a secret<span class="hidden">: {{ visible(one.name) }}</span></KeyButton>
              </template>
            </div>
          </td>
        </tr>
      </tbody>
    </table>
  </div>
</template>
