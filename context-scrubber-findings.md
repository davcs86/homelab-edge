# Context Scrub — Findings

Low-signal context surfaced by `/context-scrubber` (mode `scan`) on 2026-12-02 from branch `ccr-0ad176f2-oqusnc` at commit `bf8e5f1` — the repo state this audit reflects. Each row is a line in an **auto-loaded** context file (CLAUDE.md, AGENTS.md, context-constitution.md, …) or an opted-in `scrubberExtraTargets` doc that an agent would find for free, that no longer resolves, that is duplicated, or that the code now contradicts. This is a report for triage; trimming is **gated** (`/context-scrubber apply`), never automatic. Every row cites both the context line and the evidence it fails. Re-run `/context-scrubber` to re-audit; run `/context-constitution` to add the knowledge that *passes*.

> **Scope of this pass.** `CLAUDE.md` (`AGENTS.md` is a symlink to it — audited once), `docs/context-constitution.md`, `docs/context-constitution-findings.md`, plus `scrubberExtraTargets` `README.md` and `docs/decisions.md`. All 24 `CLAUDE.md#Context Guide` rows resolve on disk; every `EDGE-*` evidence anchor grepped still resolves. The three agent-facing files are in good shape — the real drift is four `docs/decisions.md` entries the code now contradicts.

## Summary

Savings are **measured** — lines and characters counted directly from the files by script, never estimated. No tokenizer was available this run, so no token count is given (at most `≈ chars ÷ 4`). `n/m` = a grounded finding whose exact span was not isolated (a clause inside a longer line, or a sub-finding inside a span already measured in another row); it carries no savings claim. "Span; upper bound" = the whole flagged passage; a trim / move leaves a pointer or heuristic behind, so the real saving is smaller.

| Category | Findings | Measured lines | Measured characters | of which removable outright | Unmeasured rows |
|---|---|---|---|---|---|
| Stale citations | 1 | 0 | 0 | 0 | 1 |
| Restated (agent reads for free) | 1 | 2 | 220 | 0 | 0 |
| Cross-file duplication | 3 | 25 | 3,369 | 0 | 1 |
| Contradicted by code | 8 | — | — | — (never `apply`-deleted) | — |
| Should be just-in-time | 1 | 1 | 2,389 | 0 | 0 |
| Brittle / over-specified | 1 | 1 | 1,555 | 0 | 0 |
| Bloat / low-value prose | 1 | 0 | 0 | 0 | 1 |
| **Removable / relocatable total** (excludes keep-but-verify + contradicted) | 8 | 29 | 7,533 (≈ 1,883 tokens, `chars ÷ 4` approximation) | 0 | 3 |
| Keep-but-verify (unconfirmed) | 13 | — | — | — | — |

## Stale citations

Citations whose **content anchor** no longer resolves (**CF-N13**). Drifted `~L` hints are not listed.

| Context line | Evidence it fails | Why | Suggested action | Measured |
|---|---|---|---|---|
| `docs/decisions.md#Known traps` — "Staging is a public name on 443…" — "see \"Staging is `xstockstrat-staging.public.<domain>`\" above" | `docs/decisions.md` — no entry carries that title; the entry is now "The apps are `xstockstrat.public.<domain>` and `xstockstrat-staging.public.<domain>`, one view for every client" | cross-reference to a renamed entry | re-ground to the current entry title | n/m |

## Restated (agent reads for free)

Lines that repeat what is plain in the file an agent would edit, a manifest, or a doc/CI file it already loads.

| Context line | Evidence it fails | Why | Suggested action | Measured |
|---|---|---|---|---|
| `CLAUDE.md#homelab edge — CLAUDE.md` — "Ansible (run from GitHub Actions) for one DigitalOcean droplet: headscale + embedded DERP/STUN, Caddy… a pgBackRest repo." | `README.md` (opening paragraph); and it omits Authelia, lldap and the tenants now in `roles/stack/templates/compose.yml.j2` / `tenants/` | restates the README overview and has drifted from it (lower confidence — it orients the agent in two lines) | trim to the README pointer, or refresh the list | 2 L / 220 ch (span; upper bound) |

## Cross-file duplication

The same rule/fact in more than one context file (or twice in one). Keep the copy highest in the tree.

| Context line | Evidence it fails | Why | Suggested action | Measured |
|---|---|---|---|---|
| `docs/context-constitution.md#EDGE-14` — one kind of name per zone | `CLAUDE.md#Rules` rule 8 (root; keeper); also `README.md` and `docs/decisions.md#Known traps` ("Each zone holds one kind of name.") | the rule is stated in four places; the constitution header says it "does not restate `CLAUDE.md`" | trim EDGE-14 to its unique why (MagicDNS collision, DNS-route asymmetry) or make it a Pointers row | 1 L / 805 ch (span; upper bound) |
| `README.md#Documentation` — mirrors `CLAUDE.md#Context Guide` nearly row for row | `CLAUDE.md#Context Guide` | deliberate by audience (humans vs agents) — but every routing edit must be made twice | keep; consider a one-line pointer to the Context Guide instead (owner call) | 24 L / 2,564 ch (span; upper bound) |
| `docs/context-constitution.md#EDGE-04` (Authelia hash-compare, no handler) ↔ `docs/decisions.md#Known traps` ("SSO P1 … deliberately has no handler", "A failed play loses the handlers it had queued") | each cross-references the other | low priority | keep the constitution rule; leave the decisions entry as the why | n/m |

## Contradicted by code

Context claims the code now disproves — **defects (CF-N9), not scrub targets**. Every row is routed to `/context-constitution`'s findings log / refresh and carried as `keep-but-verify`; excluded from the removable total; **`apply` never deletes it**. ⚠ = touches an authz/authn/secret boundary. Rows that sit in a `context-constitution-findings.md` describe an *open defect the code has since fixed* — the remedy is a `/context-constitution refresh` retiring them to `## Resolved` (**CF-N12**).

| Context line | Evidence it fails | Why | Suggested action | Measured |
|---|---|---|---|---|
| `docs/decisions.md#Known traps` — "**The UI health path is the one UI route public on prod.** … every other `/trader` path stays 404 there" | `inventories/prod/group_vars/all/main.yml#edge_sites` (both sites `ui_public: true`); `roles/stack/templates/Caddyfile.j2` (`{% if site.ui_public %}` serves the whole UI); contradicts the file's own "The apps are … the whole UI is internet-facing" entry | the whole UI is public on both sites | route to findings log — fix the claim (via `/context-constitution`); never `apply`-deleted | — |
| `docs/decisions.md#Known traps` — "**Staging is a public name on 443, and Caddy isolates it…**" — "Staging is now `xstockstrat-staging.<domain>`"; "would let the VM reach prod's `@tailnet` handler" | `inventories/prod/group_vars/all/main.yml#staging_public_hostname` (`xstockstrat-staging.{{ public_zone }}`); `.github/workflows/verify.yml` (`.public.$d` targets); `scripts/portal-zones-test.py` asserts `@tailnet remote_ip` is absent | hostname moved to the `public` zone; the `@tailnet` handler no longer exists | route to findings log — fix the claim (via `/context-constitution`); never `apply`-deleted | — |
| `docs/decisions.md#Known traps` — "**Rate-limit zone names are global across sites.** … prefixed with … (`xstockstrat_`, `xstockstrat-staging_`, `webhooks-mcp_`)" | `inventories/prod/group_vars/all/main.yml#edge_sites` (`name: xstockstrat-portal`, `xstockstrat-staging-portal`) — zones render `xstockstrat-portal_…` | two of the three example prefixes are stale | route to findings log — fix the claim (via `/context-constitution`); never `apply`-deleted | — |
| `docs/decisions.md#Known traps` — "**A route name cannot equal a node's MagicDNS name.** … The edge-facing name is `xstockstrat-staging-ui`" (also cited as EDGE-14's why) | grep `xstockstrat-staging-ui` (excluding the Gatus `-ui-vm` / `-ui-public` probes) across `roles/`, `inventories/`, `policy/`, `scripts/`, `.github/`: zero hits | that route name no longer exists; the edge-facing name is `xstockstrat-staging.public.<domain>` | route to findings log — fix the claim (via `/context-constitution`); never `apply`-deleted | — |
| `docs/context-constitution.md#EDGE-13` — "A port change for ntfy (`2586`) … touches every literal: ntfy in compose, Caddyfile (`@ntfy`) and Gatus" | `roles/stack/templates/ntfy-server.yml.j2#listen-http` (`":2586"`); `roles/monitoring/tasks/main.yml` (`NTFY_URL=http://127.0.0.1:2586/…`) | the "every literal" list misses two sites | add the two sites (refresh job); never `apply`-deleted | — |
| `docs/context-constitution.md#Candidate rules` — "verify hardcodes `hs.`, `xstockstrat.`, `xstockstrat-staging.` (plus an `other.` negative probe) only" | `.github/workflows/verify.yml` (targets now include `auth.public`, `lldap.private`, `commsgun.*`, `happybaby.*`; app names are `.public.`) | the "why suspected" is stale; the underlying question (no `webhooks-mcp.public` probe) stands | reword (refresh job) | — |
| `docs/context-constitution.md` header + `#Pointers` — "`CLAUDE.md` `## Rules` 1–7 is a process list" | `CLAUDE.md#Rules` now has rule 8 — a codebase invariant, not process | rule count / characterisation drifted | correct on the next `/context-constitution refresh` | — |
| `docs/context-constitution-findings.md#Open questions` — "verify now requires `GET /trader/api/health` = 200, so the daily run also fails while the prod app is offline" | `.github/workflows/verify.yml` (`::warning … app check is temporarily non-fatal`); `README.md#Rebuild from scratch` step 7 | no longer reproduces — the check is non-fatal under a `TODO(verify)` | re-run `/context-constitution refresh` → retire to `## Resolved`, or restate as "when to restore fail-closed" (CF-N12) | — |

## Should be just-in-time

Accurate content that is auto-loaded but belongs behind a pointer. Relocate + leave a pointer; never a bare delete.

| Context line | Evidence it fails | Why | Suggested action | Measured |
|---|---|---|---|---|
| `docs/context-constitution.md#EDGE-11` — one ~2.4K-char cell with per-tenant wiring for webhooks-mcp, commsgun and happybabytracker | each `tenants/<name>/manifest.yml` header already cites EDGE-11 | narrow to one tenant at a time (lower confidence — the constitution is itself read on demand) | move-to the per-tenant runbooks / manifest headers + keep the general rule (service DNS name is `<tenant>-<service key>`; mirrored secret checks) | 1 L / 2,389 ch (span; upper bound) |

## Brittle / over-specified

Instruction blocks that steer the agent too rigidly. Keep the intent as a heuristic.

| Context line | Evidence it fails | Why | Suggested action | Measured |
|---|---|---|---|---|
| `docs/context-constitution.md#EDGE-04` — per-task enumeration ("Two core env-file tasks still notify one… 'Caddy secrets'… 'Gatus secrets'… Authelia's config and a tenant's secret files use an unconditional hash-compare…") | `roles/stack/tasks/main.yml` (`notify:` sites — accurate today) | enumerates sites a principle covers (lower confidence) | trim to a heuristic: "`env_file` needs no handler; a bind-mounted file needs a hash-compare restart task, not a handler; the two legacy notify sites stay as they are" | 1 L / 1,555 ch (span; upper bound) |

## Bloat / low-value prose

Filler/history that shapes no agent action.

| Context line | Evidence it fails | Why | Suggested action | Measured |
|---|---|---|---|---|
| `README.md` (opening paragraph) — "secrets are SOPS ." | — | stray space / truncated clause | fix the typo | n/m |

## Context budget (file-level)

Whole context files whose **measured** size strains attention. Advisory — a prompt to review/split, never an automatic removal. Soft budget ~2,000 characters per auto-loaded file. Biggest first.

| File | Measured lines | Measured characters | Over soft budget? |
|---|---|---|---|
| `docs/decisions.md` | 507 | 61,903 | yes |
| `docs/context-constitution.md` | 85 | 20,480 | yes |
| `README.md` | 181 | 13,574 | yes |
| `docs/context-constitution-findings.md` | 73 | 8,883 | yes |
| `CLAUDE.md` | 87 | 7,433 | yes |

5 of 5 audited files exceed the soft budget; total audited context = 112,273 characters.

## Silent skills (weak trigger surface)

_None._ Scanned: `0` (the repo defines no `SKILL.md`) · excluded as symlinked-out: `0`.

## Keep-but-verify (unconfirmed — CF-1)

Suspected low-signal, but not grounded by evidence in this pass (or an owner decision is needed). Never trimmed by `apply`.

- `CLAUDE.md#Context Guide` — "`docs/decisions.md` § SSO" — there is no SSO heading (only `## Design decisions`, `## Known traps`); the content is the bold bullets "SSO is Authelia, not a custom identity provider" / "SSO P1 (Authelia, lldap) runs hardened". Not stale (content resolves). What would confirm: re-anchor to the bullet title — status: **unverified**
- `docs/context-constitution.md` and `docs/context-constitution-findings.md` headers — "last refreshed 2026-11-15 … commit `45e0b71`" while both files carry content dated to 2026-12-02 (tenant model, EDGE-15) — stale provenance stamp (metadata, not a finding — CF-N13). Resolve by re-running `/context-constitution refresh` — status: **unverified**
- `docs/context-constitution.md#EDGE-15` Why cell — JSON-Schema / ECMA-262 regex-translation parenthetical — suspected just-in-time (home: `scripts/tenant_model.py` docstring). What would confirm: owner agrees the docstring/spec § 6.3 carries it — status: **unverified**
- `README.md#Repository map` (23 lines / 2,508 chars, measured) — a directory listing an agent gets from `ls`; human-facing. What would confirm: whether README is meant to stay human-only context — status: **unverified**
- `docs/decisions.md#Known traps` — "Staging is a public name on 443…" carries 8443/connector-check history that two later entries supersede — suspected bloat; the file's stated purpose is durable reasoning. What would confirm: owner call — status: **unverified**
- `docs/context-constitution.md#EDGE-09` — "(×5)" pin sites — suspected incomplete: `roles/stack/tasks/main.yml` ("PyYAML for the SSO sync (pinned)") is a sixth, Ubuntu-archive site. What would confirm: owner intent on whether EDGE-09 covers it — status: **unverified**
- `docs/context-constitution.md#EDGE-06` — cites commit `f2d43b2`; not checkable from this shallow clone. What would confirm: `git cat-file -e f2d43b2` on a full clone — status: **unverified**
- `docs/context-constitution.md#Candidate rules` — pgBackRest versions "must equal" (no assert found) and `init-secrets` concurrency (no `concurrency:` key) — still unconfirmed candidates; valid as candidates — status: **unverified**
- `docs/context-constitution-findings.md#Open questions` — `Caddyfile.j2#log default` exclude row under-describes (now also `http.log.error.public_zone`); "Open markers: `TODO(verify)` ×2" count drifted (auditor counts five outside plans/specs). What would confirm: a refresh re-count — status: **unverified**
- `docs/decisions.md#Known traps` — "`caddy reload` keeps ACME jobs… probes every managed SNI" under-describes (`_cert_check` also probes tenant public-route hostnames). What would confirm: whether the doc should list them — status: **unverified**
- `README.md#Rebuild from scratch` step 1 — "five ed25519 keys" — not checked against `secrets/README.md` / `.sops.yaml` — status: **unverified**
- `CLAUDE.md#Rules` 1, 6, 7 overlap the protected contract's items 1 and 4 — the contract cites them as its enforcers, so this looks intentional. What would confirm: owner intent — status: **unverified**
- Home-side / Proxmox / DB-host entries in `docs/decisions.md` and the external `davcs86/webhooks-mcp` contract row were not checked — they describe hosts/repos outside this repo's code — status: **unverified**

## Protected blocks (reported, never trimmed)

Sentinel-wrapped blocks owned by `/context-constitution` — excluded from the audit and from trimming (**CF-N11**).

| Block | Location | Marker |
|---|---|---|
| behavioral contract | `CLAUDE.md#How to Act` (lines 1–28) | `context-forge:behavioral-contract` |

---
_Surfaced by [context-forge](https://github.com/davcs86/agent-plugins). These are low-signal lines to trim, not rules to keep — nothing grounded is dropped (**CF-N8**). Re-run `/context-scrubber` to re-audit._
