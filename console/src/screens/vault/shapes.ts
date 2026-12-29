// What the server says of a level's vault, as `screens/vault.py` answers it. No answer holds a
// secret: `secret` is a word for whether there is one.
import type { Issue } from '../../api'

export type SecretState = 'set' | 'not_set' | 'needs_none' | 'gone' | 'deleted'
export type Settings = Record<string, string | number | boolean>

export interface LastTest {
  run_id: string
  status: string
  started_at: string
  finished_at: string | null
  /** The first code of a test that failed. */
  code: string | null
}
export interface Profile {
  id: string
  /** The artifact that it is, by which links and Ctrl+K know it. */
  artifact_id: string | null
  name: string
  platform: string
  /** `prod`, `dev`, another tag, or none: every session can use it. */
  environment: string | null
  classification: string
  settings: Settings
  connector: Record<string, unknown>
  secret: SecretState
  created_at: string
  updated_at: string
  archived_at: string | null
  last_test: LastTest | null
  /** It was changed since its last test. */
  changed: boolean
}
export interface Listed { profiles: Profile[] }

/** Something of the level that names a profile, and fails without it. */
export interface Naming { type: string; name: string }
export interface OneProfile {
  profile: Profile
  /** Why its last test failed. */
  error: { code: string; message: string; hint?: string | null } | null
  named: Naming[]
  /** Of how many `named` are the first. */
  total: number
  runs: { run_id: string; operation: string; status: string; started_at: string; opened_by: string | null }[]
}

/** A setting that a form asks for on a platform, in the platform's own words. `stands_for`: the needed
 * settings that it stands for, together with the others that say so. `number`: whether it is a whole number and no
 * text; null when its platform doesn't say. */
export interface Asked { name: string; help: string; example: string; required: boolean; stands_for: string[]; number: boolean | null }
export interface PlatformForm {
  name: string
  module: string
  /** `secret`: what it is, in words; null on a platform that needs none. */
  form: { settings: Asked[]; more: Asked[]; secret: string | null }
  /** What its connector takes, with what each is when a profile does not say. */
  fields: { name: string; default?: unknown; help?: string }[]
}
export interface Forms {
  platforms: PlatformForm[]
  /** What a new profile is classified as, by its tag; `internal` for any other. */
  classification_by_environment: Record<string, string>
}

export interface Changed { name: string; id: string; run_id: string; has_secret?: boolean; changed?: string[] }
/** A secret was put on the clipboard: which copy it is, and how long it stays. */
export interface Copied { profile: string; copy: string; clears_in_s: number; run_id: string; warnings?: Issue[] }
export type ClipState = 'on' | 'cleared' | 'changed' | 'unknown'
/** What became of the last secret this level copied; nothing was, when `copy` is null. */
export interface OnClipboard { copy: string | null; profile: string | null; state: ClipState | null; left_s: number }
