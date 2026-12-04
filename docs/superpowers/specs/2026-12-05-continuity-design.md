12/5 C:\invest 스레드에 프로젝트 범위로 붙여 처음 실제로 썼다

# SAI 0.2.0: continuity in working sessions

The owner requested an upgrade and publication, then supplied four concrete requirements. Implement all four in order, starting with conversation accumulation. The first line above is owner-reported context; reading C:\invest\.claude\settings.local.json confirmed project-scoped SessionStart/UserPromptSubmit handlers using the installed Python 3.13 package. Do not publish private investment conversations or character data.

## Intent and constraints

- An ordinary hook conversation must carry into tomorrow: 10 distinct submitted user prompts increase a visible turn counter and affection/trust; a dated daily note appears in memories and in a fresh session. A submitted prompt is not proof of a successful assistant response.
- Automatically capture only bounded, verbatim user-message excerpts, labelled as such. No extra model call, inferred biography, assistant statement, or fabricated summary. Show IDs/text/source and allow deletion. Deleting today's daily note suppresses its recreation for that day; it also removes its stored excerpts. Explicit memories remain separate.
- Preserve existing characters, explicit memories, OFF, command idempotency, character isolation, and fail-open hooks. No retrospective import of private transcripts. Keep schema 1; use additive JSON state fields and namespaced meta keys with the existing transactional SQLite store.
- Python >=3.11, standard library only, English default UI and retained Korean documentation. Public release remains a pilot. Existing Codex native activation is unverified and cannot be promoted to PASS from contract tests.

## Approaches

1. Model-generated daily summaries: potentially richer, but extra quota, inference errors and a new failure path.
2. Deterministic dated excerpts: selected implementation; zero extra model requests, inspectable provenance and reliable deletion. Tradeoff: it is a short activity note, not a semantic summary or full transcript.
3. Manual remember only: preserves current behavior but fails the requested automatic continuity.

The user authorized the outcome and publication. The implementation choices below are the implementer's, not additional owner policy.

## Behavior

### 1. Conversation accumulation

Count nonblank ordinary UserPromptSubmit text while enabled. Exclude slash commands and recognizably machine-generated notifications. Use session_id plus prompt_id/turn_id/event_id for replay protection; with no stable event identifier count deliveries and document this limit rather than deduplicating identical text that may be legitimate. Duplicate events remain consumed across character switches.

Store total submitted conversation turns and per-local-day turns. Every fifth ordinary turn grants +1 affection and +1 trust, capped to two such grants per local day; unresolved concern prevents automatic trust gain. No automatic forgiveness or changed irritation. Standalone successful ordinary replies use the same record path without a second affection reward (their existing action already supplies it). Old states default new counters to zero.

One daily memory per character and local calendar date: date, count, and the latest three distinct bounded input excerpts, maximum 120 characters each. The record is expressly user text, not an asserted fact. Existing explicit-memory limit stays 100 and excludes daily records. Status includes total/today turns, memory count and latest daily note. /sai memories must actually return the requested list with IDs to the host; current code loses non-action command output.

### 2–3. Character settings and work mode

Keep temperament presets for compatibility; add personality, speech_style, address, occupation, relationship_context (free text), mode (companion/work), and initial_affection/initial_trust (0..100). Add a profile command to update these fields on the selected existing character without recreation, memory loss or toggling OFF. Starting values apply only at creation; profile can explicitly set current affection/trust. A work character can keep lover/friend framing while performing a job. Continuity instructions prohibit acting like a first meeting when relationship_context or saved history exists; no invented past events.

Guided start accepts a sentence directly at the temperament prompt and saves it as personality, preserving case. Add optional speech/address/work/relationship/initial-value prompts before the single create transaction; cancellation leaves saved state untouched.

### 4. Compact hook context

Cache a digest per session/cwd in the same database, without storing private prompt copies in the cache. Emit full guidance on SessionStart (including resume/compact), unknown session, profile/character/mode/explicit memory/concern or mood changes. Routine progression counters and today's daily note use a single JSON-escaped update line with current values and the daily memory ID/text. A new session gets full context including prior daily memories. Forget forces a full refresh and an instruction to stop relying on removed SAI memories; previously displayed host transcript cannot be erased by SAI. OFF is always explicit. Standalone calls always use full context because each backend invocation is independent.

## Verification and publication

Owner clarification during implementation: a real work-thread reply framed warmth and rigorous judgment as incompatible, proposed switching the companion on only at night, and volunteered that the companion was acting. This undermined the requested combined work/relationship mode. Remove performative framing from the generation guidance, preserve the selected relationship during professional disagreement, and leave mode/timing decisions to the user. Answer direct questions about AI identity honestly; do not claim human feelings or human experiences. Verify using synthetic analogues of the reported situation; do not publish the private quoted reply.

- First reproduce missing ordinary-hook turn/memory behavior with a regression test; preserve FAIL evidence.
- Exercise 10 distinct prompt events, replay, identical text with different IDs, OFF, blank/commands, character switch, forgotten-day suppression, day rollover, malformed payloads and concurrent transactions.
- Test legacy state compatibility, Unicode free text, integer bounds, profile edit while OFF, onboarding cancellation, and full/compact/full refresh behavior across sessions and deletion.
- Actual installed wheel outside checkout: CLI + hook subprocess checks, ten prompts, new-session prior-day recall with synthetic fixture time/date explicitly labelled. Real Claude native hook smoke using synthetic data and an isolated SAI_HOME; existing production config should load updated package without replacement. Record actual host output separately from simulations.
- Bump both versions to 0.2.0, English/Korean docs and release notes; review code, run suite and package verification, publish GitHub tag/release/wheel under existing authorization, verify CI and anonymously downloaded asset hash.
- Back up tracked source and the installed user database on E: before changing installation. Never reset the live character or invent its profile values. Remove this task's temporary files only; preserve earlier evidence and failed attempts.
