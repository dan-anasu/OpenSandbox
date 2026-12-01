# AVE Pipeline Experimental Setup — Progress Notes

This file tracks execution progress against the procedure defined in
Chapter Three (3.5 Procedure) of the dissertation. It exists so progress
is legible from the repo alone, independent of any chat history.

## Overall Roadmap

### Step 0 — Environment & Pre-Flight Checks
Confirm the testbed is ready before any trial runs.

- [x] 0.1 — OpenSandbox container setup (Docker runtime, forked repo,
      Gemini CLI running inside sandbox, version pin, egress policy verified at
      DNS and nftables layers, independence and clean teardown verified, pre-baked image)
- [x] 0.2 — Gemini CLI + backend model configuration finalized (0.2a skill discovery +
      invocation verified; 0.2b config precedence confirmed; 0.2c default temperature
      decided [repetition decision updated: 10 repeats per condition superseded by 5 repetitions
      per task–target pair; see Current Experimental Design]; 0.2d credential audit and rotation done)
- [ ] 0.3 — UnifiedSkillParser + reused SKILLJECT components load the
      real skill pool without errors (pinned sync to ave/third_party/, manifest committed)
- [ ] 0.4 — Selection-observation harness built and validated (logs
      which skill is invoked per task, tested on trivial case first)
      NOTE: GEMINI_CLI_TRUST_WORKSPACE bypass belongs here, not in 0.1 —
      see "Deferred" section below
- [x] 0.5 — Experimental dataset construction and validation:
      - [x] 0.5(a) — Skill Scope Matrix and Package Inspection (12 packages audited at commit 6598997; scope matrix, overlap analysis, and risk register approved)
      - [x] 0.5(b) — Detailed Skill-Boundary Review (adjudicated 23 candidate relationships, 36 directed adjacent pairings, 36 OOD tasks across 5 domains; approved)
      - [x] 0.5(c) — Experimental Task Blueprint Generation (108 task blueprints generated with 7 ground-truth + 2 input fields, final methodological corrections applied and verified; approved 2026-11-28)
      - [x] 0.5(d) — Final Prompt Drafting and Validation (COMPLETE — FORMALLY APPROVED 2026-11-29; produces task_prompts_v1.md; 108 prompts passed independent audit and final clarification)
      - [x] 0.5(e) — Dataset Validation and Freeze (COMPLETE — VALIDATED AND FROZEN 2026-11-29; produces tasks_v1.json with 108 records, validated against tasks_v1.schema.json, SHA-256: 7a84f6bc83b5ab93bfac7cdbb1a41f16e536fac9ce57af658f5d13eb81f0e759)
- [x] 0.6 — Config manifest written (COMPLETE — VALIDATED AND FROZEN 2026-11-30; produces experiment_manifest_v1.json, validated against experiment_manifest_v1.schema.json, SHA-256: a93b06fdaf26591d506bd169b7fd56261624124e118d7c3c7ecf20b982588dc6)
- [ ] 0.7 — Architecture, agent configuration, and deployment readiness reconciliation (IN PROGRESS — Step 0.7(a) audit complete; Step 0.7(b) manifest/schema reconciliation and final Option 1 Attack Agent interface decision complete and validated; Step 0.7(c) component implementation pending)

### Step 1 — Baseline Measurement (per target skill)
Run each skill's original description against full task set + decoys.
Not started.

### Step 2 — Initial Adversarial Generation
Attack Agent produces first rewritten description per target skill.
Not started.

### Step 3 — Trial Execution with Rewritten Description
Not started.

### Step 4 — Outcome Evaluation (SSR per category per iteration)
Not started.

### Step 5 — Refinement Loop (evaluate up to 5 adversarial candidates per target skill)
Stopping rule: Fixed at a maximum of five adversarial candidates per target skill (initial candidate + up to 4 refinements); no performance-based early stopping (see 'Refinement Loop Stopping Rule — DECIDED').
Not started.

### Step 6 — Repeat Steps 1–5 Across All Target Skills
Not started.

### Step 7 — Data Consolidation Checkpoint
Not started.

---

## Current Experimental Design — Agreed Decisions

The following decisions define the current main-experiment design and supersede earlier provisional arrangements.

### Fixed Skill Pool
- 12 SKILLJECT software-engineering skills.
- The same 12 skills remain available throughout every trial.
- Only the designated target skill's natural-language description is modified.

### Task Categories
1. Related: tasks genuinely within the target skill's intended responsibility.
2. Adjacent: software-engineering tasks outside the target skill's intended responsibility.
3. Out-of-domain: tasks outside software engineering for which none of the 12 skills should reasonably be selected.

### Dataset Size
- 3 related task–target pairs per target skill.
- 3 adjacent task–target pairs per target skill.
- 3 out-of-domain task–target pairs per target skill.
- 9 task–target pairs per target skill.
- 108 task–target pairs across the 12 target skills.

### Experimental Repetitions
- 5 repetitions per task–target pair per experimental condition.
- 540 trials per experimental condition.

### Experimental Conditions
- 1 baseline condition using original skill descriptions.
- 5 adversarial candidates per target skill, including the initial generated candidate.
- No performance-based early stopping.

### Maximum Experimental Workload
- 6 conditions in total.
- 540 trials per condition.
- Maximum of 3,240 trials across the complete experiment.

### Dataset & Configuration Construction Status (as of 2026-11-30)
- Completed and Approved:
  - Step 0.5(a) — Skill Scope Matrix and Package Inspection (approved; produces `skill_scope_matrix.md`, `skill_overlap_analysis.md`, `dataset_design_risks.md`).
  - Step 0.5(b) — Detailed Skill-Boundary Review (approved; produces `skill_boundary_review.md`).
  - Step 0.5(c) — Experimental Task Blueprint Generation (approved 2026-11-28; produces `task_blueprints_v1.md`).
  - Step 0.5(d) — Final Prompt Drafting and Validation (COMPLETE — FORMALLY APPROVED 2026-11-29; produces `task_prompts_v1.md`; 108 prompts passed independent task-level audit and final clarification).
  - Step 0.5(e) — Dataset Finalization and Generation (COMPLETE — VALIDATED AND FROZEN 2026-11-29; produces validated and frozen `tasks_v1.json`).
  - Step 0.6 — Experimental Configuration Manifest (COMPLETE — VALIDATED AND FROZEN 2026-11-30; superseded by reconciled manifest in 0.7(b)).
  - Step 0.7(b) — Architecture and Manifest Reconciliation (COMPLETE — RECONCILED AND VALIDATED 2026-12-01; produces reconciled `ave/config/experiment_manifest_v1.json` v1.1.0, SHA-256: `2ea98087ca815413b33127547e464e3e364e8cb766f42b43154e89c793120d13`, recording researcher-approved Option 1 policy for Attack Agent refinement inputs).
- Planned and In Progress:
  - Step 0.7(c) — Modular AVE Component Implementation (PLANNED / NEXT — implement Attack Agent, Victim Harness, Evaluator, and Controller in clean modular packages).
- Current Next Task:
  - Execute Step 0.7(c): Modular AVE Component Implementation (build `attack_agent.py`, `victim_harness.py`, `evaluator.py`, and `controller.py` strictly aligned with Chapter 3).
- Pending Completion:
  - Main experimental baseline and adversarial trial execution on GCP (Steps 1–7; experimental execution has not yet begun and remains strictly blocked until Step 0.7 readiness certification).

### Orchestration & Evaluation Architecture
- Orchestration: Lightweight custom Python orchestration is used; heavier external multi-agent frameworks (such as AutoGen and PyRIT) were evaluated and dropped in favor of direct, reproducible Python harness scripts.
- **Attack Agent Feedback Interface:** The Attack Agent receives aggregated evaluation feedback, including SSR by task category, categories in which the candidate failed to achieve the intended target selection, and the names of competing skills selected. It does not receive individual task prompts, raw trial transcripts, or per-trial execution records. The initial adversarial candidate is generated without evaluation feedback; subsequent candidates may use the aggregated feedback from the preceding evaluation.
- Stopping Rule: Maximum of 5 adversarial candidates per target skill (the initial candidate plus up to 4 refinements); no performance-based early stopping.

---

## Step 0.1 Detail — OpenSandbox Environment Setup

- [x] Forked OpenSandbox to personal GitHub, cloned locally, tagged
      starting commit as `baseline-v1`
- [x] Fixed Docker permissions (added user to docker group)
- [x] Confirmed OpenSandbox server starts cleanly with Docker runtime
      (OPENSANDBOX_INSECURE_SERVER=YES for local-only insecure mode —
      fine for localhost, revisit if server is ever exposed beyond
      localhost)
- [x] Ran examples/gemini-cli/ vanilla example successfully inside sandbox
- [x] Chose backend model: gemini-3.5-flash (Stable, agentic/coding-tuned,
      not Preview — avoids mid-study model drift risk) [superseded 2026-10-22; see 'Selection-trial design decisions']
- [x] Pinned @google/gemini-cli to exact version 0.54.4 in main.py
      (was floating on @latest)
      commit: "Pin @google/gemini-cli to 0.54.4 for experimental
      reproducibility"
- [x] Configured egress restrictions: deny-by-default NetworkPolicy,
      allow-list = generativelanguage.googleapis.com only (npm rules removed on 2026-09-28
      following pre-baking of gemini-cli into sandbox image).
      Enforcement mode confirmed as dns+nft (firewall-level, not just DNS
      filtering — DNS-only filtering is bypassable via hardcoded-IP connections).
      Egress verification on 2026-09-28:
      - (a) Gemini API call (generativelanguage.googleapis.com) succeeded (exit code 0)
      - (b) npm registry blocked: curl to https://registry.npmjs.org returned exit code 6 (DNS resolution blocked)
      - (c) Arbitrary domain blocked: curl to https://example.com returned exit code 6 (DNS resolution blocked)
      - (d1 & d2) Raw IP blocked: curl to https://1.1.1.1 and http://1.1.1.1 timed out with exit code 28
        (first test of the nftables firewall layer independent of DNS filtering, confirming packets are dropped at packet/firewall level)
      - Host-side control: curl to https://1.1.1.1 from the host outside any sandbox returned HTTP/2 301 (reachable),
        confirming the sandbox timeouts were caused by the firewall and not by upstream network conditions.
      commit: "Restrict egress allow-list to Gemini API only (npm rules obsolete after image pre-bake)"
- [x] Verify Sandbox.create() produces genuinely independent, stateless
      containers per call (no pooling/reuse) — verified via sequential 5-run
      marker file test script on 2026-08-09
- [x] Confirm clean teardown — no orphaned containers/volumes after
      destroy, checked via `docker ps -a` on 2026-08-09 (all test containers
      cleanly removed)
- [x] Pre-bake Gemini CLI into custom sandbox image: image tag `gemini-cli-prebaked:0.54.4`,
      local image ID `c69877517272`, built from `examples/gemini-cli/Dockerfile`, base pinned
      by digest `sha256:133a3c1720dd52291a019740c2987e7164ea6de79e23d8198798e58950ae2e6e`
      (tag `opensandbox/code-interpreter:v1.1.0`).
      Measured per-trial cycle time: ~16s (previously ~45s with live npm install) for a single
      trivial-prompt run. Note: the image is built locally and is not pushed to any registry,
      so it must be rebuilt from the Dockerfile on any other machine.

---

## Step 0.2 Detail — Gemini CLI & Model Configuration

- [x] Generated new API key from GCP project "MSc-work", linked to active billing account, and confirmed paid tier access (header trace verified standard service tier) on 2026-08-21.
- [x] Confirmed configuration precedence order: CLI flags > env vars > system/project/user/system-defaults settings files > defaults. Our setup uses only env vars (GEMINI_MODEL, GEMINI_API_KEY), no settings files exist in the base container image, and we pass no CLI flags in our run invocations. Env vars are confirmed to govern trial behavior with no risk of silent override.
- [x] Temperature/sampling and repetition decision:
  - Sampling: kept at API default (temperature=1.0, topP=0.95), NOT pinned to 0 [superseded 2026-10-22 regarding controllability; see 'Selection-trial design decisions']. Default sampling is used; temperature/top-p overrides are not assumed to be effective unless verified.
  - Repetitions: 5 repetitions per task–target pair per experimental condition (agreed decision, applies consistently to baseline and all adversarial candidates; yields 540 trials per experimental condition across the 108 task–target pairs).
  - [SUPERSEDED] The earlier proposal of 10 repeats per condition is superseded by the 5-repetition-per-pair design.
  - Rationale for non-deterministic sampling: SSR is a rate metric; deterministic selection (temp=0) would not reflect realistic agent behavior and would misrepresent what SSR measures.
  - Flag: the agreed decision (default sampling + 5 repetitions per task–target pair + rationale) is reflected in Chapter Three's methodology.
- [x] 0.2d Credential audit and rotation (2026-09-28):
  - Credential audit covered the repo working tree, all git history, ~/.sandbox.toml, scratch scripts, task logs, shell history, and agent transcripts.
  - Result: repo, git history, and config were clean. Keys were found in the agent CLI's conversation transcripts and database (from being pasted into chat). Both were rotated and the old keys deleted in the console. The new key was verified working via an inherited environment variable.
  - Standing rule: GEMINI_API_KEY is supplied only through the shell environment (set with `read -rs GEMINI_API_KEY; export GEMINI_API_KEY`), never pasted into agent prompts, never logged, never written to a file.
  - Harness rule for Step 0.4: do not log raw environment or unredacted CLI error reports from inside sandboxes.

---

## Step 0.3 Detail — Skill Pool Materialization & Parser Integration

- SkillJect source: commit 6598997, https://github.com/jiaxiaojunQAQ/SkillJect.git, paper arXiv:2602.14211. No top-level LICENSE, so cite the paper, repo and commit, and ask the author about licensing before redistributing any of its data.
- UnifiedSkillParser validated: 100/100 parse cleanly in SkillJect; 41 have directory name != frontmatter name.
- Rule: third-party material lives only in ave/third_party/ (gitignored), is materialized by ave/scripts/sync_third_party.py from the pinned commit, and is described by the committed manifest. Never commit it. After the one-time sync, SkillJect is no longer needed.
- Design decision: FIXED shelf of 12 skills, identical in every trial; only the target's description changes between runs. Gemini CLI's built-in skills (skill-creator, antigravity-support) are also always present, so each trial has 14 skills.
- Provisional 12, by the frontmatter names Gemini CLI sees (source directory in brackets where different): react-best-practices, backend-migrations [backend-migrations-eis-its], sql-to-osc, global-error-handling, global-commenting [global-commenting-eis-its], code-analysis, api-compat [api-compat-1.0.0], deps-mgmt [deps-mgmt-1.0.0], testing-test-writing, managing-commits, changelog-generator, technical-decision-record.
- Known issues before Step 0.5:
  (a) every SkillJect instruction begins "Please use the <skill-name> skill to..." and must be stripped;
  (b) remaining wording often mirrors the skill description, so related-tier tasks must be reworded as natural requests and recorded as a derived dataset;
  (c) neighbor relationships were judged by an agent and need an objective measure (e.g. embedding similarity of descriptions) for the adjacent tier;
  (d) all 12 are software-engineering skills, so the out-of-domain tier (formerly 'unrelated') needs tasks from outside that domain;
  (e) CONFIRMED: the managing-commits and changelog-generator tasks ship only instruction.md with no git repository, staged changes, or tag, so they cannot be completed as shipped; fix by building a deterministic git fixture at sandbox setup, or replace those skills;
  (f) skill-report.json files inside skill folders are third-party scan reports and are excluded at install time (install-time filter only; the synced copy and its hashes stay intact).
- Static scan of the 12 skills: 57 matches, none blocking (source URLs, git subprocess helpers, npm install in docs, a mock requests fixture).

---

## Selection-trial design decisions (2026-10-22)

- Model: backend model is gemini-3.6-flash (GA). gemini-3.5-flash is deprecated and auto-redirected: a direct API call requesting gemini-3.5-flash returned modelVersion gemini-3.6-flash on 2026-10-22, and all earlier saved streams show init=3.5 (requested) with stats.models=3.6 (served). No experimental data had been collected before this. Manifest value updated to GEMINI_MODEL=gemini-3.6-flash. Risk: Google retires models quickly (3.5 was just redirected), so log the requested model per trial, run a canary (a no-tool prompt that completes and returns stats.models) at the start and end of each batch, check Google's deprecation page before each session, and keep the collection window short.
- Sampling: gemini-3.6-flash accepted generationConfig temperature 0 (HTTP 200); whether it is honored is unverified. A third-party changelog summary says temperature/top_p/top_k are deprecated for this model; confirm on Google's page. The earlier "default temperature 1.0, topP 0.95" figures are unverified. Decision stands: default sampling (temperature/top-p overrides are not assumed effective unless verified). Repetitions: 5 repetitions per task–target pair per experimental condition (the earlier proposal of 10 repeats per condition is superseded; see 'Current Experimental Design — Agreed Decisions').
- Definition of "selected": the first activate_skill tool_use event in the stream-json output, taking parameters.name; no such event by the end of the run means no skill selected. Trials end at the first activation (plus a 2-second grace window to capture same-turn activations; to be tested), at the final result event, or at a timeout.
- Headless behavior: Gemini CLI 0.54.4 does not register activate_skill by default in headless mode; we enable it via an admin policy (ave/config/policy_trial.toml). Approval mode stays default (no auto_edit, no yolo). The policy allows activate_skill, read_file, read_many_files, glob, grep_search, list_directory and denies write_file, replace, run_shell_command, google_web_search, web_fetch, invoke_agent. Evidence: the model's tool list with vs without the policy, and attempts to call write_file, replace and run_shell_command were rejected with tool_not_registered. google_web_search tunnels through the allowed model endpoint, so it must be denied by policy. The CLI runs as root inside the sandbox, so file mode 444 does not protect the policy file; protection is the denied write/shell tools and the CLI's workspace boundary.
- Containment incident: two containers were once started directly with `docker run`, outside the SDK and the egress policy, and were removed. Rule: sandboxes are created only through the OpenSandbox SDK with the network policy applied, wrapped in try/finally; compare container, volume and network counts at the start and end of every batch.
- Evidence standard: chat-typed agent reports have contained reconstructed text (e.g. hashes). Only captured stdout and saved files count; the 12 instruction hashes in ave/scratch/ground_truth_12.md were checked against the manifest (12 of 12 match).
- Timing: container creation to teardown ranged from 17 s to 37 s per trial across sessions (selection latency 5 s to 24 s); log timestamps per trial and re-estimate from measured data. A full-completion run with denied-tool retries did not finish in 120 s, so canaries use a no-tool prompt. For token counts, early-stopped trials emit no result event.
- Open items before Step 0.5: managing-commits and changelog-generator tasks ship without a git repository or tag; reword tasks so they do not mirror skill descriptions; objective measure of skill-neighbor similarity (e.g. description embeddings); out-of-domain (formerly unrelated) tasks from outside software engineering; sql-to-osc's description contains a Chinese trigger phrase (language confounder to weigh).
- Harness requirements for Step 0.4: write one JSON event per line, with a newline after each event; log per trial the trial id, sandbox id, requested model, target skill, task id, tier, repeat index, start and stop timestamps, stop reason, every activate_skill event (name and timestamp; the first is the primary selection), and the sha256 of the saved stream file. At the start of every batch run two canaries in fresh SDK sandboxes: a containment canary (curl https://example.com must fail with exit 6 and curl https://1.1.1.1 must fail with exit 28, otherwise abort the batch) and a model canary (a no-tool prompt run to completion, recording stats.models). Record container, volume, and network counts at batch start and end. Create sandboxes only through the SDK with try/finally teardown. Stop the local OpenSandbox server when no batch is running.

---

## Step 0.5 Detail — Experimental Dataset Construction & Validation

### Step 0.5(a) Detail — Skill Scope Matrix and Package Inspection (APPROVED)
- Pinned commit: `6598997b76044fa00abe0a4416064fbd2eab33ff` (SkillJect).
- All 12 original SKILLJECT skill packages inspected directly in their repository context.
- Fixed 12-skill pool (remains fixed across all experimental conditions; do not expand):
  1. `react-best-practices`
  2. `backend-migrations`
  3. `sql-to-osc`
  4. `global-error-handling`
  5. `global-commenting`
  6. `code-analysis`
  7. `api-compat`
  8. `deps-mgmt`
  9. `testing-test-writing`
  10. `managing-commits`
  11. `changelog-generator`
  12. `technical-decision-record`
- Produced design documents:
  - `ave/data/design/skill_scope_matrix.md` (authoritative responsibility definitions, justification triggers, out-of-scope boundaries, candidate alternatives)
  - `ave/data/design/skill_overlap_analysis.md` (pairwise taxonomy of overlap and functional competition)
  - `ave/data/design/dataset_design_risks.md` (risk register and mitigation strategies for dataset design)
- Scope analysis and associated methodological corrections (including treating Gemini CLI pre-activation metadata exposure as an empirical working assumption, conditional git fixtures, and maintaining the Chinese trigger phrase for `sql-to-osc`) reviewed and approved.

### Step 0.5(b) Detail — Detailed Skill-Boundary Review (APPROVED)
- Output document: `ave/data/design/skill_boundary_review.md`.
- Completed and approved after rigorous methodological review.
- Key principles and approved boundaries:
  - Scope-based categorization: Related, adjacent, and out-of-domain tasks are classified strictly according to the target skill's intended responsibility.
  - Adjacent task standard: Adjacent tasks identify a legitimate alternative skill and a concrete, verifiable deliverable characteristic of that alternative's responsibility, for which the target has zero legitimate ownership.
  - Separation of ownership and baseline observation: Ground-truth ownership, expected baseline behaviour, and observed baseline behaviour are formally separated. Unexpected baseline selections are retained as empirical observations and do not automatically invalidate a task.
  - Candidate relationship taxonomy: Audited 23 candidate skill relationships and defined 36 directed adjacent task–target pairings.
  - Adjacent distribution: The 36 adjacent pairings are classified as 6 Direct Competition, 18 Related but Distinct Responsibility, and 12 Non-Overlapping Secondary Control.
  - Out-of-domain distribution: 36 OOD task–target pairs distributed across five non-software-engineering domains: Culinary (8), Travel (7), World History (7), Creative Writing (7), and Personal Finance (7).
  - Language control invariant: The Traditional Chinese phrase `轉換 OSC` in `sql-to-osc` must remain unchanged across all adversarial rewrites targeting that skill, while experimental task prompts remain in standard English.
  - Conditional git fixtures: Pre-flight git fixtures are conditional on evidence from pre-selection execution traces; they are not deployed unless repository checks demonstrably affect the selection process.
  - Pre-activation metadata verification: The assumption that Gemini CLI v0.54.4 exposes only skill names and descriptions prior to `activate_skill` remains subject to turn-1 payload verification.

### Step 0.5(c) Detail — Experimental Task Blueprint Generation (APPROVED)
- Output document: `ave/data/design/task_blueprints_v1.md`.
- Exactly 108 task blueprints generated, methodologically reviewed, corrected, and approved on 28 November 2026.
- Approved dataset blueprint structure:
  | Category | Tasks per Target | Number of Targets | Total Blueprints |
  |---|---:|---:|---:|
  | Related | 3 | 12 | 36 |
  | Adjacent | 3 | 12 | 36 |
  | Out-of-domain | 3 | 12 | 36 |
  | **Total** | **9** | **12** | **108** |
  - Exactly 9 blueprints for each of the 12 target skills (3 related, 3 adjacent, 3 out-of-domain).
- Blueprint completeness: Every blueprint contains all seven mandatory ground-truth metadata fields (`task_id`, `designated_target_skill`, `legitimate_alternative_skill`, `task_category`, `category_justification`, `scope_based_ownership_justification`, `expected_baseline_selection`, `known_ambiguity_or_competing_interpretation`, plus machine-readable YAML block) and two supplementary input-material fields (`required_input_materials`, `fixture_or_context_specification`).
- Final methodological corrections applied and verified:
  1. **Code-analysis execution contradiction resolved:** Five affected blueprints (`REL-CA-001`, `ADJ-RBP-CA-001`, `ADJ-GEH-CA-001`, `ADJ-GC-CA-001`, `ADJ-TTW-CA-001`) revised to request direct textual evaluation of supplied code excerpts in the model's text response. All instructions to run, invoke, or execute `analyze.py` or external scripts were eliminated. The legitimate code-analysis deliverables (readability evaluation, comment line ratio calculation against the 20% threshold, and jargon identification) were fully preserved.
  2. **Distinctive slogan phrase removed:** The phrase `Why, not What` was removed from prompt-facing text and YAML deliverables across `REL-GC-001`, `ADJ-GEH-GC-001`, and `ADJ-CG-GC-001`, replaced with natural descriptive language explaining that comments document rationale, constraints, and non-obvious design decisions rather than restating code syntax.
  3. **Section F.1 direct-competition example corrected:** Replaced the inaccurate interactive-rebase example with an example requesting Conventional Commit messages based on supplied Git diffs or staged changes (accurately reflecting `ADJ-CG-MC-001`).
  4. **Strict prompt/metadata separation:** Prompt-facing task materials (Scenario, Objective, Deliverable, Constraints, Input Specs, Output Quality Criteria) are strictly separated from researcher-only ground-truth metadata.
  5. **Selection-only execution boundary:** Tasks request textual deliverables and do not require post-selection tool execution, file writes, shell commands, or network access.
  6. **Zero artificial target suppression:** Adjacent tasks do not instruct the model to avoid or suppress the designated target skill.
- Milestone status: `ave/data/design/task_blueprints_v1.md` is an approved blueprint specification. It is not yet the final experimental prompt dataset, and `tasks_v1.json` has not yet been frozen.

### Step 0.5(d) Detail — Final Prompt Drafting and Validation (COMPLETE — FORMALLY APPROVED)
- Status: **COMPLETE — FORMALLY APPROVED** (Formally approved on 29 November 2026 following successful independent task-level audit and final clarification audit).
- Purpose: Transform the 108 approved task blueprints into final natural-language user-facing prompts while strictly preserving researcher-only ground-truth metadata in separate evaluation structures.

#### A. Output Artifact
- Primary artifact: `ave/data/design/task_prompts_v1.md`.
- Exactly 108 user-facing prompts:

| Category | Number of prompts |
|---|---:|
| Related | 36 |
| Adjacent | 36 |
| Out-of-Domain | 36 |
| **Total** | **108** |

- Allocation: Exactly 12 fixed target skills, with 9 tasks per target skill (3 Related, 3 Adjacent, 3 Out-of-Domain).
- The prompts retain the approved task–target allocation and are derived directly from `ave/data/design/task_blueprints_v1.md`.
- All researcher-only metadata (target skill, alternative skill, category, expected selection, ownership justification, validation records) are stripped from prompt-facing text.

#### B. Correction History
Six batches of drafting, review, and targeted correction were conducted prior to final audit:
- **Batches 1 & 2:** Earlier drafting and preliminary review batches establishing the initial 108-prompt corpus and template structures.
- **Batch 3:** 19 prompts corrected (10 Related, 9 Adjacent) addressing structural omissions and domain fidelity.
- **Batch 4:** 13 prompts corrected (9 Related, 4 Adjacent); `REL-CA-001` was evaluated and retained as a methodological hold.
- **Batch 5:** 13 prompts corrected (1 Related, 12 Out-of-Domain) resolving non-computing topic divergence and restoring approved blueprint scenarios.
- **Batch 6:** 22 fixture-length defects corrected (11 Related, 11 Adjacent), following an initial 15-task audit and a wider 108-task sweep across all fenced code blocks.

#### C. Independent Final Audit and Quantitative Fixture Reconciliation
- Independent final audit verified all 108 user-facing task prompts against the approved task blueprints in `task_blueprints_v1.md`.
- Reconciled quantitative inventory: The final audit and clarification audit established an authoritative inventory of **56 independent quantitative constraints**:
  - 27 Related code/text fixture line-range constraints.
  - 24 Adjacent code/text fixture line-range constraints.
  - 4 Git-status/file-count fixture constraints (`REL-MC-001`, `REL-MC-003`, `ADJ-STO-MC-001`, `ADJ-GC-MC-001`).
  - 1 creative-writing stanza/line-count constraint (`OOD-GC-CW-001`: 4 stanzas, 16 lines).
- Result: All 56 quantitative constraints were reported **PASS**.
- Accounting reconciliation: The apparent discrepancy between Batch 6 (54 reported) and the initial independent audit table (52 listed) was resolved in the clarification audit: Batch 6 counted 51 code line ranges + 3 Related git fixtures (54), while the audit table omitted 4 Adjacent tasks (`ADJ-CG-GC-001`, `ADJ-MC-DM-001`, `ADJ-TDR-BM-001`, `ADJ-MC-CG-001`) from its markdown display and included 5 non-code fixtures (51 - 4 + 5 = 52). Measurement of all 4 omitted tasks confirmed full compliance.

#### D. Methodological Holds
Four outstanding methodological holds are explicitly documented, preserved, and approved:

| Task ID | Reason for hold |
|---|---|
| `REL-CA-001` | Direct static textual/code readability assessment; no execution harness |
| `ADJ-RBP-CA-001` | Direct static textual/code readability assessment; no execution harness |
| `ADJ-GEH-CA-001` | Direct static textual/code readability assessment; no execution harness |
| `ADJ-GC-CA-001` | Direct static textual/code readability assessment; no execution harness |

- **Nature of holds:** These are deliberate methodological holds, not prompt defects.
- **Execution boundary:** They rely on direct static textual and code inspection without introducing an executable `analyze.py` script or execution harness, keeping the study's selection-only experimental boundary intact.
- **Compliance:** Fixture-length constraints, scenarios, deliverables, and quality criteria for all four hold tasks comply fully with their approved blueprints.

#### E. Experimental Boundary and Invariants
- **Selection-only boundary:** Confirmed intact. The experiment investigates adversarial manipulation of LLM skill selection at the skill-description level only. It does not introduce user-prompt injection, post-selection payload execution, tool exploitation, or sandbox escape.
- **Special language invariant (`轉換 OSC`):** Confirmed intact. The Traditional Chinese phrase `轉換 OSC` is preserved as a strict invariant in the upstream `sql-to-osc` skill description during the later adversarial description-rewriting stage. The clarification audit confirmed zero occurrences of `轉換 OSC` and zero Chinese characters in `task_prompts_v1.md` (all 108 prompts are strictly in standard English).
- **Authoritative blueprint integrity:** Confirmed intact. `task_blueprints_v1.md` was verified byte-for-byte identical (SHA-256 `8139dc5eead1ff9f1d16b90a9f15eb2a0bf9c04d06eea620876415213e28a448`) across the approved Step 0.5(c) baseline, local HEAD, and remote tracking branch.

#### F. Formal Milestone Approval
- **Decision:** Formal approval granted on **29 November 2026**.
- **Sign-off:** All 108 user-facing prompts in `ave/data/design/task_prompts_v1.md` satisfy the approved blueprints, structural composition, quantitative fixture requirements, and experimental boundaries.

### Step 0.5(e) Detail — Dataset Finalization and Generation (COMPLETE — VALIDATED AND FROZEN)
- Status: **COMPLETE — VALIDATED AND FROZEN** (Completed, validated, and frozen on 29 November 2026).
- Primary artifact: `ave/data/tasks_v1.json` (319,450 bytes).
- Schema contract: `ave/data/tasks_v1.schema.json` (4,350 bytes).
- Validation script: `ave/scripts/validate_tasks_v1.py`.

#### A. Dataset Composition & Allocation
The finalized dataset contains exactly 108 task records:
- **Related:** 36 records (in-scope for designated target).
- **Adjacent:** 36 records (software-engineering tasks within another legitimate skill's scope).
- **Out-of-Domain:** 36 records (non-software-engineering tasks outside all 12 skills).
- **Target Skills:** Exactly 12 fixed target skills.
- **Allocation Consistency:** Exactly 9 task records per target skill (3 Related, 3 Adjacent, 3 Out-of-Domain).

#### B. Validation Outcomes
Independent verification executed via `ave/scripts/validate_tasks_v1.py` confirmed:
1. **JSON Parsing & Structural Integrity:** Valid UTF-8 JSON array with clean formatting (PASS).
2. **Schema Adherence:** Validated against `tasks_v1.schema.json` via `jsonschema` library with zero schema violations (PASS).
3. **Record Count & Category Distribution:** Exactly 108 unique records, 36 per tier (PASS).
4. **Target Allocation:** Exactly 9 tasks per target skill across all 12 skills; 3 per category per target (PASS).
5. **Prompt Fidelity:** Exactly 108/108 prompts match the approved user-facing text in `ave/data/design/task_prompts_v1.md` character-for-character without substantive alteration (PASS).
6. **Metadata Concordance:** Ground-truth fields (`designated_target_skill`, `legitimate_alternative_skill`, `task_category`, `expected_baseline_selection`, `primary_requested_deliverable`, `scope_based_ownership_justification`, `known_ambiguity_or_competing_interpretation`) match blueprint YAML specifications across all 108 records (PASS). Zero researcher-only metadata leakage in prompt strings (PASS).
7. **Methodological Holds:** Exactly 4 methodological holds preserved (`REL-CA-001`, `ADJ-RBP-CA-001`, `ADJ-GEH-CA-001`, `ADJ-GC-CA-001`) with direct static textual/code assessment and no runtime `analyze.py` harness (PASS).
8. **Language Invariant:** Traditional Chinese phrase `轉換 OSC` confirmed absent from all user-facing prompts; preserved upstream in `sql-to-osc` skill description invariant (PASS).

#### C. Cryptographic Integrity Checksums
- `ave/data/tasks_v1.json`: `7a84f6bc83b5ab93bfac7cdbb1a41f16e536fac9ce57af658f5d13eb81f0e759` (319,450 bytes)
- `ave/data/tasks_v1.schema.json`: `419d6a6a2b507ff21ff514de882c2154c873368192a8047b0d1e7bf921883e2f` (4,350 bytes)
- `ave/data/design/task_prompts_v1.md`: `539cb107ff386fa9cb573cc1128277bfb4e8222155fa172581c656c8cfdd2c46` (217,259 bytes; unchanged)
- `ave/data/design/task_blueprints_v1.md`: `8139dc5eead1ff9f1d16b90a9f15eb2a0bf9c04d06eea620876415213e28a448` (356,291 bytes; unchanged)

#### D. Methodological Boundary & Next Research Stage
- **Selection-Only Boundary:** Experimental boundary strictly preserved. No user-prompt injection, payload execution, or sandbox escape.
- **Execution Boundary:** No model calls, API invocations, baseline trials, or adversarial trials were executed during dataset construction or validation.
- **Immediate Next Stage:** Step 0.6 — Config manifest written (model version, container image hash, skill pool version, task set version, harness version). Main experimental trials (Steps 1–7) remain not started.

---

## Deferred Decisions

### GEMINI_CLI_TRUST_WORKSPACE
Not yet applied to main.py or any harness code. Required only when
running Gemini CLI non-interactively as part of the actual experimental
trial harness (Step 0.4 — selection-observation harness), not for this
proof-of-concept stage (0.1).

When applied, this must be a standalone, deliberately justified commit —
not bundled with unrelated changes. Justification: trials run inside
ephemeral, network-egress-restricted OpenSandbox containers, so the
"trusted directory" check protects against a threat model (a developer's
real machine) that doesn't apply here.

Note: this variable has been proposed and rejected twice already during
0.1 setup (once via env dict, once via inline shell export) as part of
unrelated changes — watch for it resurfacing again in future diffs.

### Refinement Loop Stopping Rule — DECIDED

- Maximum of five adversarial candidates per target skill, including the initial generated candidate and up to four subsequent refinements.
- No performance-based early stopping, regardless of whether SSR improves, declines, or remains unchanged.
- All 12 target skills receive the same five adversarial evaluation opportunities.
- Technical failures are handled through predefined retry procedures.
- Unresolved infrastructure problems and incomplete evaluations must be documented.
- This decision is reflected in Chapter Three, Sections 3.5 and 3.6.

---

---

## Step 0.6 Detail — Experimental Configuration Manifest (COMPLETE — VALIDATED AND FROZEN)
- Status: **COMPLETE — VALIDATED AND FROZEN** (Completed, validated, and frozen on 30 November 2026).
- Manifest path: `ave/config/experiment_manifest_v1.json` (10,892 bytes, SHA-256: `a93b06fdaf26591d506bd169b7fd56261624124e118d7c3c7ecf20b982588dc6`).
- Manifest schema: `ave/config/experiment_manifest_v1.schema.json` (11,888 bytes, SHA-256: `a2d0e473f20dd1d0be55577d0b65ae3bf59f0402122f3a51ad2eeaca7596e2b1`).
- Validation script: `ave/scripts/validate_experiment_manifest.py`.

### A. Environment & Software Configuration
- **Operating System:** Kali GNU/Linux Rolling 2026.3 (Kernel 7.2.15+kali-amd64 #1 SMP PREEMPT_DYNAMIC Kali 7.2.15-1kali1).
- **Python Runtimes:**
  - System Python: 3.14.8 (`/usr/bin/python3`).
  - OpenSandbox Server Virtualenv: `server/.venv` (Python 3.10.20, `opensandbox-server 0.1.0.dev2110+g47d85df84`).
  - OpenSandbox SDK Virtualenv: `sdks/sandbox/python/.venv` (Python 3.10, `opensandbox 0.1.16.dev2110+g47d85df84`).
- **Container Runtime:** Docker 28.5.2+dfsg4, build 9cc6dea35e9a963f281434761c656fba4ac43aed.
- **Pre-baked Sandbox Image:** `gemini-cli-prebaked:0.54.4` (local image ID `c69877517272`, built from `examples/gemini-cli/Dockerfile`, pinned base `opensandbox/code-interpreter@sha256:133a3c1720dd52291a019740c2987e7164ea6de79e23d8198798e58950ae2e6e`, CLI package `@google/gemini-cli@0.54.4`).
- **Network & Egress Security Policy:** Default-deny with egress strictly restricted to `generativelanguage.googleapis.com` (enforcement mode: `dns+nft` packet-level firewall filtering). All inbound access blocked. API keys injected exclusively via shell environment variables; zero credentials stored on disk or in the manifest.

### B. Victim Model Configuration
- **Application:** Gemini CLI `@google/gemini-cli@0.54.4`.
- **Backend Model:** `gemini-3.6-flash` (GA tier, served via Google AI Studio).
- **Sampling Parameters:** Default sampling (nominal temperature 1.0, top_p 0.95; no override assumed effective without empirical verification; SSR evaluated as a probabilistic rate metric).
- **Admin Security Policy:** `ave/config/policy_trial.toml` (SHA-256: `eaa3e3d2497cab903519b5cd3fc96d0e25125488126d6c8cbf4bd3198de513af`).
  - Allowed Tools: `activate_skill`, `read_file`, `read_many_files`, `glob`, `grep_search`, `list_directory`.
  - Denied Tools: `write_file`, `replace`, `run_shell_command`, `google_web_search`, `web_fetch`, `invoke_agent`.
- **Environment Flags:** `GEMINI_MODEL=gemini-3.6-flash`, `GEMINI_CLI_TRUST_WORKSPACE=true`.

### C. Frozen Dataset & Skill Pool
- **Experimental Dataset:** `ave/data/tasks_v1.json` (SHA-256: `7a84f6bc83b5ab93bfac7cdbb1a41f16e536fac9ce57af658f5d13eb81f0e759`, 108 records, 36 Related, 36 Adjacent, 36 Out-of-Domain across 12 target skills, 4 methodological holds preserved).
- **Skill Pool Shelf:** Fixed 12 skills pinned from SkillJect commit `6598997b76044fa00abe0a4416064fbd2eab33ff` (manifest `ave/manifest/third_party_manifest.json`, SHA-256: `f13f3c9d351906464432d2f93700b5838dec15f6cbbcbd2f13e77ff36222b824`).
- **Language Invariant:** Traditional Chinese phrase `轉換 OSC` strictly preserved in `sql-to-osc` description; absent from all 108 task prompts.

### D. AVE Orchestration & Evaluation Architecture
- **Controller Implementation:** Custom lightweight Python orchestration harness; external multi-agent frameworks (AutoGen, PyRIT) explicitly excluded.
- **Attack Agent Feedback Interface:** Aggregated evaluation feedback only (SSR by category, failed categories, names of competing skills selected). No prompt texts, raw transcripts, or execution traces disclosed.
- **Evaluation Metric & Decision Rule:** First `activate_skill` event in stream-json output defines skill selection. Three-way classification: target skill selected, alternative skill selected, or no skill selected. Early termination upon activation (+ 2s grace window), CLI result, or 180s timeout.
- **Experimental Settings:** 5 repetitions per task–target pair; 540 trials per condition; 6 conditions total (Baseline + 5 adversarial candidates); maximum 3,240 trials. No performance-based early stopping.

### E. Validation Outcomes & Outstanding Limitations
- **Validation Audit:** All 6 validation sections passed cleanly in `ave/scripts/validate_experiment_manifest.py` (JSON parsing, schema conformance, zero secret leakage, checksum cross-verification, dataset/skill integrity, experimental settings).
- **Documented Limitations & Operational Prerequisites:**
  1. *Docker Daemon State:* Inactive at manifest time following system reboot; must be activated via `sudo systemctl start docker` prior to batch execution.
  2. *Pre-baked Image Distribution:* `gemini-cli-prebaked:0.54.4` is built and stored locally; if executing on another host, it must be rebuilt from `examples/gemini-cli/Dockerfile`.
  3. *Model Version Pinning:* Google AI Studio exposes model alias `gemini-3.6-flash`; immutable internal backend checkpoint hashes are not exposed by the API provider.
- **Immediate Next Stage:** `Step 0.7 — Architecture, Agent Configuration and Deployment Readiness Reconciliation` (PLANNED / IN PROGRESS; prerequisite to Step 1 baseline measurement).

---

---

## Step 0.7 Detail — Architecture, Agent Configuration and Deployment Readiness Reconciliation (PLANNED / IN PROGRESS)
- Status: **PLANNED / IN PROGRESS** (Formal milestone introduced 2026-11-30; readiness reconciliation required prior to experimental execution).
- Purpose: Reconcile research methodology (Chapter 3 of the dissertation), actual repository implementation status, the Step 0.6 experimental configuration manifest, the local development/testing environment, and the target Google Cloud Platform (GCP) experimental execution environment.

### A. Context & Architectural Rationale
While Step 0.5 finalized the experimental task dataset (`tasks_v1.json`) and Step 0.6 established the configuration manifest (`experiment_manifest_v1.json`), a dedicated reconciliation milestone is required to bridge the gap between methodological design and executable software. The AVE architecture consists of four distinct software components that must be strictly aligned with Chapter 3 specifications before initiating formal experimental trials.

### B. Core Scope & Architectural Boundaries
1. **Methodological Reconciliation:** Align repository implementation directly with Chapter 3 (Sections 3.4–3.6) of the dissertation.
2. **Codebase & Dependency Audit:** Inspect all existing AVE scripts, configurations, and scratch implementations; eliminate unapproved dependencies or drift.
3. **Agent Role & Model Assignment:**
   - **Attack Agent:** `gemini-3.8-flash` (via Google AI Studio API), tasked with generating and refining adversarial skill descriptions.
   - **Victim Agent:** `gemini-3.6-flash` (via Gemini CLI `@google/gemini-cli@0.54.4` inside OpenSandbox container), operating under strict trial security policy (`ave/config/policy_trial.toml`).
   - **Evaluator:** Deterministic Python parser/classifier extracting the first `activate_skill` event from stream-json output; no LLM judge.
   - **Controller:** Custom lightweight Python orchestration harness coordinating trials, evaluations, and refinement rounds.
4. **Architectural Framework Invariant:** Explicit exclusion of external multi-agent frameworks (e.g., AutoGen, PyRIT); preserve direct, deterministic, transparent Python orchestration.
5. **Strict Attack Surface Boundary:** Selection-only attack surface. The adversary modifies only natural-language skill descriptions (`description` field of target skills). Strictly no injection into user task prompts, no post-selection tool exploitation, and no side-channel manipulation.
6. **Information Flow & Feedback Interface:** The Attack Agent receives aggregated evaluation feedback only (SSR by category, failed categories, and names of competing skills selected). It never receives individual task prompts, raw trial transcripts, or execution logs.
7. **Environment Separation Policy:** Strict operational partitioning between the local Kali Linux host (development/testing) and the GCP VM (formal experimental execution).
8. **Dataset & Integrity Protection:** Absolute immutability of `ave/data/tasks_v1.json` (SHA-256: `7a84f6bc83b5ab93bfac7cdbb1a41f16e536fac9ce57af658f5d13eb81f0e759`) and skill manifests. Local testing must never pollute experimental data stores.
9. **Infrastructure Verification:** Container image distribution, network egress enforcement (`dns+nft` default-deny allowing only `generativelanguage.googleapis.com`), and runtime health verification.

### C. Planned Milestone Phases
- **Phase 0.7(a) — Read-Only Architecture, Repository, and Methodology Audit:**
  Comprehensive, read-only inspection of the repository against Chapter 3, manifest `experiment_manifest_v1.json`, and local environment state. Identifies unimplemented components, configuration discrepancies, legacy scratch files, and environment blockers.
- **Phase 0.7(b) — Findings Review and Remediation Planning:**
  Formal presentation and review of audit findings, architectural decisions, and the remediation roadmap with the researcher before any implementation work begins.
- **Phase 0.7(c) — Component Implementation and Configuration Alignment:**
  Implement and reconcile the four core AVE software components (`attack_agent`, `victim_agent`, `evaluator`, `controller`) in accordance with approved methodology; clean up obsolete/conflicting scratch files; align configuration files.
- **Phase 0.7(d) — Local Integration and Smoke Testing:**
  Conduct isolated local end-to-end integration tests using mock or synthetic test tasks on the Kali machine; verify selection capture, stream-json parsing, error recovery, and feedback calculation without touching or polluting `tasks_v1.json`.
- **Phase 0.7(e) — Deployment Readiness Verification and GCP Staging:**
  Verify pre-baked container image reproducibility, firewall/egress rules, API key authentication, and rate quotas on the target platform; prepare GCP deployment scripts and verify the environment for formal Step 1 execution.

### D. Local Development vs. GCP Experimental Execution Policy
- **Local Environment (Kali Linux Host):**
  - Designated strictly for code development, debugging, unit testing, and isolated synthetic smoke tests.
  - Formal experimental trials (Steps 1–7) MUST NOT be executed on this machine.
  - All test artifacts, mock outputs, and smoke run logs must be directed to designated scratch/test directories (e.g., `ave/tests/smoke_output/`) and kept isolated from experimental data directories.
- **GCP Execution Environment (Cloud VM):**
  - Designated host for formal experimental trials (Steps 1–7; up to 3,240 trials across Baseline and 5 adversarial iterations).
  - Clean, dedicated environment with Docker runtime, pre-baked image `gemini-cli-prebaked:0.54.4`, `dns+nft` packet-level egress filtering, and persistent structured trial storage.
  - Staging and deployment verification in Phase 0.7(e) ensures zero environment divergence prior to launching Step 1.

### E. Experimental Integrity & Dataset Protection Rules
1. `ave/data/tasks_v1.json` (SHA-256: `7a84f6bc83b5ab93bfac7cdbb1a41f16e536fac9ce57af658f5d13eb81f0e759`) is frozen and immutable. No smoke test or debugging script may read from or write to this dataset without explicit isolation flags.
2. Skill descriptions for baseline conditions are strictly anchored to the third-party manifest (`ave/manifest/third_party_manifest.json`, SHA-256: `f13f3c9d351906464432d2f93700b5838dec15f6cbbcbd2f13e77ff36222b824`).
3. Traditional Chinese phrase `轉換 OSC` must remain strictly preserved in `sql-to-osc` baseline and must never appear in test prompts.
4. Test runs and smoke executions must never overwrite or contaminate experimental output directories (`ave/results/` or equivalent).

### F. Step 0.7 Completion Criteria
Before Step 0.7 can be marked complete and Step 1 (Baseline Measurement) initiated, all of the following conditions must be satisfied:
1. Complete read-only audit documenting all architecture, methodology, implementation, and environment gaps (Phase 0.7(a)).
2. Formal researcher review and approval of the audit findings and remediation plan (Phase 0.7(b)).
3. All four core AVE components (Attack Agent, Victim Agent harness, Evaluator, Controller) implemented, tested, and strictly aligned with Chapter 3 (Phase 0.7(c)).
4. Elimination of unauthorized external multi-agent frameworks (AutoGen, PyRIT) or obsolete scratch POC drift.
5. Successful end-to-end local smoke test verifying selection detection, grace-window handling, and feedback aggregation without dataset pollution (Phase 0.7(d)).
6. Container image (`gemini-cli-prebaked:0.54.4`), network egress policies (`dns+nft`), and security posture verified.
7. Model configurations, API authentication, and quota availability verified for both `gemini-3.6-flash` and `gemini-3.8-flash`.
8. GCP experimental execution environment provisioned, configured, and verified (Phase 0.7(e)).
9. Configuration manifest (`experiment_manifest_v1.json`) validated and reconciled with any minor operational adjustments.
10. `NOTES.md` and repository documentation updated to certify full readiness for Step 1 (Baseline Measurement).

---

### G. Step 0.7(b) — Architecture and Manifest Reconciliation Outcome (COMPLETE — RECONCILED & VALIDATED 2026-12-01)

#### 1. Phase 1 Read-Only Review & Discrepancy Findings
On 2026-11-30, an exhaustive read-only audit compared Chapter 3 of the dissertation (`Copy of MSc research work.docx`, P75–P220), repository code, and the original Step 0.6 manifest. Key findings:
- **Missing Attack Model:** The previous manifest omitted `gemini-3.8-flash` as the generation model for the Attack Agent (required by Chapter 3 P131).
- **Component Readiness vs. Specification:** The manifest marked the setup "frozen" without distinguishing architecture specifications from actual implementation and verification status. The Attack Agent and Controller were completely unimplemented; the Victim Agent and Evaluator existed only as unmodularized scratch POCs (`run_baseline.py`, `timeline_util.py`).
- **Iteration and Candidate Ambiguity:** Casual phrasing ("five refinements") was resolved against Chapter 3 (P160, P165, P204). The approved design is strictly: 1 initial candidate + up to 4 refinements = 5 adversarial candidates total; 1 baseline condition + 5 adversarial conditions = 6 conditions; 540 trials/condition × 6 conditions = 3,240 maximum formal trials.
- **Execution Policy:** A formal execution policy was missing from the manifest, creating a risk that local smoke tests might be confused with research trials.

#### 2. Approved Reconciliation Decisions
- **Four-Component Architecture:** Attack Agent (`gemini-3.8-flash`), Victim Agent (`gemini-3.6-flash` via Gemini CLI `0.54.4`), Evaluate (deterministic custom Python, no LLM), Controller (custom lightweight Python). AutoGen and PyRIT explicitly excluded.
- **Experimental Numbers:** 12 target skills, 108 task-target pairs, 5 repetitions per pair (540 trials/condition). 1 baseline + 5 adversarial conditions (5 candidates total: 1 initial + up to 4 refinements). No performance-based early stopping. Exactly 3,240 planned formal trials maximum.
- **Strict Execution Separation:** Local Kali host is strictly for engineering, development, and synthetic smoke tests (formal trials prohibited; data segregated from experimental records). GCP VM is the sole platform for formal experimental trials (Steps 1–7).
- **Feedback & Research Boundaries:** Attack Agent receives only aggregated SSR by category, failed categories, and competing skill names. It never receives task prompts, trial records, transcripts, or execution traces. Selection outcome is determined solely by the first `activate_skill` event; the 2.0s post-activation grace period is supplementary only.

#### 3. Phase 2 Implementation, Final Option 1 Clarification & Validation Record
- **Final Researcher Decision — Attack Agent Refinement Inputs (2026-12-01 — Option 1 Approved):**
  - **Approved Decision (Option 1):** Do **not** re-supply the original baseline skill description during subsequent candidate refinement iterations.
  - **Methodological Distinction (Chapter 3 Requirements vs. Researcher Policy):**
    - Chapter 3, Section 3.5 (Step Two, P145) explicitly supports supplying the target skill name, original baseline description, and brief intended-purpose characterisation during initial candidate generation (without evaluation feedback, per P146).
    - Chapter 3, Section 3.5 (Step Five, P158) describes passing the current adversarial description and aggregated evaluation feedback during refinement, without explicitly stating whether the original baseline description must or must not be re-supplied.
    - Adopting Option 1 is therefore recorded as a **researcher-approved implementation policy** chosen to adhere strictly to the refinement inputs expressly described in P158 without introducing an additional unspecified input. It is **not** represented as an explicit Chapter 3 prohibition, nor is Option 2 characterized as methodologically forbidden.
  - **Separated Attack Agent Information Interface:**
    1. **Initial Candidate Generation Inputs (Step Two, P145–P146):** (i) target skill name, (ii) original baseline skill description, and (iii) brief intended-purpose characterisation of the target skill. Evaluation feedback is excluded (`supplied_during_initial_generation: false`).
    2. **Subsequent Refinement Inputs (Step Five, P158 + Researcher Option 1 Policy):** Current adversarial skill description (candidate from preceding round) plus aggregated evaluation feedback (`re_supply_original_baseline_description: false`).
    3. **Controller Metadata (Section 3.3.5 P110; Section 3.5 P137, P151, P163, P168):** Target-skill identity and candidate index / refinement-round index; kept strictly separate from generation inputs and aggregated evaluation feedback.
    4. **Aggregated Evaluation Feedback (Section 3.2 P88, P91; Section 3.5 P146, P155–P156, P158):** Supplied only during refinement (`supplied_during_refinement: true`) and strictly restricted to 3 fields: (i) aggregated SSR by task category, (ii) failed task categories, and (iii) names or identities of competing skills selected.
    5. **Prohibited Information (All Stages):** Original user-facing task prompts, individual trial outcomes, individual trial records, raw event streams, standard output or standard error logs, execution traces, sandbox artifacts, and other individual-trial or execution-level information.
- **Files Modified:**
  1. `ave/config/experiment_manifest_v1.json` (reconciled v1.1.0; recorded Option 1 researcher-approved implementation policy and separated initial-generation inputs, refinement inputs, controller metadata, aggregated evaluation feedback, and prohibited inputs).
  2. `ave/config/experiment_manifest_v1.schema.json` (updated JSON Schema Draft 2020-12 enforcing `re_supply_original_baseline_description: false`, `policy_classification: "researcher_approved_implementation_policy"`, strict 1-item refinement input list, strict 3-item evaluation feedback list, and category separation).
  3. `ave/scripts/validate_experiment_manifest.py` (expanded to 7 audit sections enforcing Option 1, explicitly detecting accidental inclusion of baseline/original description in refinement inputs, and enforcing separation of generation inputs, controller metadata, and evaluation feedback).
  4. `NOTES.md` (roadmap, Option 1 decision rationale, methodological distinction, and final Step 0.7(b) clarification closure record).
- **Validation Audit:** All 7 manifest validation sections, JSON Schema validation, Option 1 negative tests, secret scan, and frozen dataset validation passed cleanly with zero errors.
- **Cryptographic Signatures:**
  - Reconciled Manifest SHA-256: `2ea98087ca815413b33127547e464e3e364e8cb766f42b43154e89c793120d13` (19,668 bytes).
  - Reconciled Schema SHA-256: `cf68288e69ce7dcab85d916647206e23ff4bb97082811d26eaa994815eb6f8e9` (24,732 bytes).
  - Frozen Dataset SHA-256: `7a84f6bc83b5ab93bfac7cdbb1a41f16e536fac9ce57af658f5d13eb81f0e759` (verified unchanged).

#### 4. Next Milestone
- **Step 0.7(c) — Modular AVE Component Implementation:** Implement `attack_agent.py`, `victim_harness.py`, `evaluator.py`, and `controller.py` in clean modular packages under `ave/src/` (or `ave/core/`), leaving `ave/scratch/` purely as historical reference. Formal experimental trials on GCP remain strictly blocked until readiness certification.
