// What the console says of projects (src/toft/console/screens/projects.py).
import type { Issue } from '../../api'

/** How the last lint or test that toft ran ended. */
export interface Went { run_id: string; passed: boolean; finished_at: string }
export interface Newer { name: string; installed: string; newest: string }
/** What the index said when somebody last asked it: no page asks it by itself. */
export interface Outdated { run_id: string; asked_at: string; packages: Newer[] }
interface About {
  /** Its artifact's, which is its scope's. */
  id: string
  scope: string
  status: string
  purpose: string | null
  classification: string | null
  updated_at: string
  /** Null when its pyproject.toml can't be read. */
  kind: string | null
  /** Parts of the template that it lacks; null when that can't be told. */
  missing: string[] | null
  last: { lint: Went | null; test: Went | null }
  outdated: Outdated | null
}
export interface Line extends About { python: string | null; stage: string | null; problem: Issue | null }
export interface Listed { projects: Line[]; more: number }

/** Where git stands: null for the branch of a commit that is on none, and `doing` for a merge or a
 * rebase that is not over. */
export interface GitLine {
  scope: string
  branch: string | null
  doing: string | null
  changed: number | null
  /** Why a changed file in a submodule of its does not show; null when each does. */
  unseen: Issue | null
  problem: Issue | null
}
export interface Change { path: string; what: 'new' | 'deleted' | 'renamed' | 'changed' | 'conflict' }
export interface Git {
  branch: string | null
  doing: string | null
  changed: number
  unseen: Issue | null
  /** The first of them. */
  changes: Change[]
  last: { id: string; at: string; subject: string } | null
}
export interface Task { name: string; command: string; default: boolean }
/** A secret it asks for: the variables' prefix and the vault profile, never a value. */
export interface Secret { name: string; profile: string; approved: boolean }
export interface Project extends About {
  python: { pinned: string | null; venv: string | null }
  /** Null without a uv.lock, and when it can't be read: a warning says which. */
  packages: { name: string; version: string }[] | null
  /** Null when git could not say: a warning says why. */
  git: Git | null
  tasks: Task[] | null
  secrets: Secret[] | null
  port: number | null
  readme: { name: string; text: string; more: boolean } | null
}
/** What is at the place of a project that is not made yet. */
export interface Place { scope: string; there: boolean; holds: number; git: boolean }
export interface Entry {
  name: string
  kind: 'folder' | 'file' | 'link' | 'other'
  bytes: number | null
  /** How many a folder holds. */
  entries: number | null
  modified: string | null
  /** Why it is not opened, or not read. */
  why: string | null
}
export interface Folder { dir: string; entries: Entry[]; total: number; more: boolean; left_out: number }
