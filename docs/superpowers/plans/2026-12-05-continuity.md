# SAI continuity implementation plan

> **For agentic workers:** Use executing-plans in this session, task by task. Existing implementation/publication authorization applies; no new approval gate.

**Goal:** Deliver and publish all four owner-requested improvements in 0.2.0.
**Architecture:** Extend the existing schema-1 SQLite store and CLI, preserving old data. Record submitted hook prompts transactionally, provide deterministic daily memories, then cache stable context per host session.
**Tech Stack:** Python >=3.11, standard library only.
**Spec:** docs/superpowers/specs/2026-12-05-continuity-design.md

## Global constraints

- English default UI; Korean documentation retained. Do not publish private investment or character data.
- Preserve OFF, character isolation, explicit memories and fail-open hooks. Do not modify native hook trust.
- Submitted prompt count is not completed model reply count. Synthetic date rollover is not observed next-day retention.
- Full context on new/resumed/compacted session; ordinary updates one escaped line.

## Review focus

- Replay across character changes must not mutate a new character (Task 1).
- Daily deletion must remove excerpts and prevent same-day regeneration (Task 1).
- Legacy data and cancellation must preserve OFF/state/memories (Tasks 1–2).
- Profile and explicit-memory changes must invalidate cache across every session (Task 3).
- Real host event IDs, automatic notifications and absent session identity must not silently falsify counts (Tasks 1, 4).

### Task 1: Turn accumulation and daily memories

Files: sai/store.py, sai/hooks.py, sai/chat.py, sai/cli.py; tests/test_continuity.py.
Interfaces: Store.record_conversation(user, event_id=None, now=None, expected_character_id=None, reward_affection=True); Store.status returns conversation_turns, turns_today, memory_count and daily_memory. Daily entries have source='daily'; explicit entries source='explicit'.

- [x] Write regression tests: 10 prompt IDs produce 10 turns, affection 27, trust 42, one daily memory; same event replay unchanged; /sai memories exposes actual IDs/text; forgotten daily note stays absent; next date creates a new note; OFF/blank/commands do not count; conflict trust unchanged; explicit memory capacity unaffected; character replay isolation.
- [x] Run `python -B -m unittest discover -s tests -p test_continuity.py -v`; expect FAIL for missing accumulation.
- [x] Implement atomic recording using existing tables; wire ordinary hook prompts and completed standalone ordinary replies, display counters/memory/source.
- [x] Run focused then complete unittest suite; preserve failures, fix regressions and record actual results before committing.

### Task 2: Free profiles and work characters

Files: sai/engine.py, sai/store.py, sai/cli.py, sai/onboarding.py, sai/context.py; tests/test_profiles.py and affected onboarding fixtures.
Interfaces: creation fields personality/speech_style/address/occupation/relationship_context/mode/initial_affection/initial_trust; Store.profile(**changes) updates the active character without enabling it; CLI `profile` displays or changes these fields plus explicit affection/trust.

- [x] Write tests through real CLI/parser/store: Unicode text survives and enters context; work+lover+existing relationship; initial values bounds reject without mutation; profile preserves ID, memories and OFF; sentence at temperament prompt is accepted; cancellation after new prompts creates nothing.
- [x] Run focused tests RED; implement validated additive fields and guided prompts; update legacy interaction fixtures for intentional new prompts.
- [x] Run focused and complete suite; commit only checked files.

### Task 3: Full context only when needed

Files: sai/context.py, sai/store.py, sai/hooks.py; tests/test_context_cache.py.
Interfaces: build_context remains stateless/full; hook context cache records hashes under session/cwd namespaced meta keys; normal hook output a single update line including daily-memory ID/text and current progression.

- [x] Write tests: first/new/resume/compact full; ordinary next prompt single line under 1000 chars for short input; profile, switch, explicit memory, forget and concern changes full; OFF explicit; missing session full fallback; command list/delete results actually supplied.
- [x] Run RED, implement bounded cache containing digests only (no copied private text), run suite and commit.

### Task 4: Installed-path verification and publication

Files: scripts/verify_continuity.py, package version files, README.md/README.en.md/README.ko.md, docs/INTEGRATION*.md, docs/releases/0.2.0.md, docs/verification records, HANDOFF.md.

- [x] Build wheel in isolated workspace; install to isolated environment and run subprocess contract checks outside source. Exercise legacy DB, 10 prompts, deletion, date rollover and compact contexts with retained JSON evidence.
- [x] Real Claude native-hook verification with synthetic data and isolated SAI_HOME; distinguish host observation, simulated prior-day fixture and native Codex limits.
- [x] Fresh whole-branch review per requesting-code-review; resolve material findings with regression tests and suite.
- [x] Back up live DB via SQLite backup on E:, verify installation target, install tested wheel. Preserve actual character/profile values and settings.
- [x] Integrate authorized changes into main, push and publish v0.2.0 pilot/wheel; confirm CI, tag SHA and anonymous download SHA256. Preserve existing release assets.
- [x] Remove only task-created temporary files after comparison; update progress/handoff with final evidence and remaining limits.
