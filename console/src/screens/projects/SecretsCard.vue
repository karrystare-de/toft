<script setup lang="ts">
// The secrets a project asks for, by the name of its variables and of the vault profile, and their
// approval: of just those that are shown as it is asked. No page has a value.
import { computed, shallowRef } from 'vue'
import ConfirmBox from '../../components/ConfirmBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import { visible } from '../../text'
import type { Secret } from './shapes'

const props = defineProps<{ scope: string; secrets: Secret[] | null; unavailable: string | null }>()
const emit = defineEmits<{ approve: [seen: string[]] }>()
const waiting = computed(() => (props.secrets ?? []).some(({ approved }) => !approved))
const cannot = computed(() => props.unavailable ?? (!props.secrets ? 'Its pyproject.toml can’t be read' : !props.secrets.length ? 'It asks for none' : waiting.value ? null : 'They are approved as they are'))
/** Those that the question is about: what the page learns meanwhile changes nothing in it. */
const asked = shallowRef<Secret[] | null>(null)
function approve(): void {
  const seen = (asked.value ?? []).map(({ name, profile }) => `${name}=${profile}`)
  asked.value = null
  emit('approve', seen)
}
</script>

<template>
  <section class="card" aria-label="Secrets it asks for">
    <div class="row">
      <h2 class="grow">Secrets it asks for</h2>
      <KeyButton v-if="secrets?.length" act="approve" small :unavailable="cannot" @press="asked = secrets">Approve secrets…</KeyButton>
    </div>
    <p v-if="!secrets" class="muted">Its pyproject.toml can’t be read.</p>
    <p v-else-if="!secrets.length" class="muted">It asks for none.</p>
    <ul v-else class="project-secrets">
      <li v-for="secret in secrets" :key="secret.name"><span class="mono grow">{{ visible(secret.name) }} <span class="muted">from {{ visible(secret.profile) }}</span></span><span class="pill" :class="secret.approved ? 'is-success' : 'is-partial'">{{ secret.approved ? 'approved' : 'not approved' }}</span></li>
    </ul>
    <p class="muted small">Names of vault profiles only. A secret reaches the project only in the runs toft starts (tasks, tests, debug runs), as variables of the run; VS Code’s own terminal, Test Explorer and notebooks get none.</p>
    <ConfirmBox v-if="asked" over :title="`Approve secrets for ${visible(scope)}?`" keep="Cancel" does="Approve" @keep="asked = null" @act="approve">
      <span>The runs toft starts for this project will get the secret of each of these profiles, as variables of the run. toft never writes one into the project’s files.</span>
      <ul class="project-secrets">
        <li v-for="secret in asked" :key="secret.name"><span class="mono grow">{{ visible(secret.name) }}</span><span class="muted">from the profile <span class="mono">{{ visible(secret.profile) }}</span></span></li>
      </ul>
      <span class="muted small">Any code in the project can read them in such a run. When it asks for another one, it gets none until you approve again.</span>
    </ConfirmBox>
  </section>
</template>
