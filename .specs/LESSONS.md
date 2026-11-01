# LESSONS - auto-maintained by scripts/lessons.py

> Machine-owned. Do NOT hand-edit. Changes are overwritten on the next `lessons.py` write.
> Canonical state lives in `.specs/lessons.json`. Edit lessons only via the script.
> promote_threshold=2 distinct features · window_days=45 · quarantine_threshold=2

## Confirmed (load these at Specify/Design)

Corroborated across multiple features. Safe to apply as guidance.

_none_

## Candidates (under observation - do NOT load as guidance yet)

Seen once or not yet corroborated. Tracked, not trusted.

### L-001 - When auditing owner isolation, check every serializer that nests a related object for display, not only the writable relations
- signal: `ac_gap` · recurrence: 1 feature(s) · scope: `serializers` · harmful: 0
- features: isolamento-entre-usuarios
- evidence: ISOL-15 budgets/serializers.py:13 (serializers)
- last seen: 2026-09-27T19:01:02Z

### L-002 - Filter reverse-relation traversals such as subcategories by the owner of the starting object in every service that sums them
- signal: `ac_gap` · recurrence: 1 feature(s) · scope: `services` · harmful: 0
- features: isolamento-entre-usuarios
- evidence: ISOL-14 budgets/services.py:24 (services) (+1 more)
- last seen: 2026-09-27T19:26:59Z

### L-003 - State whether a rule about already-invalid persisted relations also applies to partial updates that omit the relation
- signal: `spec_precision_gap` · recurrence: 1 feature(s) · scope: `spec` · harmful: 0
- features: isolamento-entre-usuarios
- evidence: spec.md edge case 6 (ISOL-02, ISOL-17) (spec)
- last seen: 2026-09-27T19:01:03Z

### L-004 - When an edge case cites a rule owned by another spec, either assert its observable outcome or mark it explicitly as deferred
- signal: `spec_precision_gap` · recurrence: 1 feature(s) · scope: `spec` · harmful: 0
- features: isolamento-entre-usuarios
- evidence: spec.md edge case 5 (IMPORT-21) (spec) (+2 more)
- last seen: 2026-09-27T19:55:27Z

### L-005 - Define the expected response per endpoint kind when one rule covers both list filters and single-resource reports
- signal: `spec_precision_gap` · recurrence: 1 feature(s) · scope: `spec` · harmful: 0
- features: isolamento-entre-usuarios
- evidence: ISOL-13 tests/isolamento/test_relatorios.py:46 (spec) (+2 more)
- last seen: 2026-09-27T19:55:27Z

### L-006 - Include server-set relations in cross-owner data corrections even when the API never accepts them as input
- signal: `spec_deviation` · recurrence: 1 feature(s) · scope: `data-migration` · harmful: 0
- features: isolamento-entre-usuarios
- evidence: SPEC_DEVIATION core/isolation.py:28 (data-migration)
- last seen: 2026-09-27T19:01:03Z

### L-007 - Test each defensive fallback branch with the specific input it exists to block, not only with an ordinary valid object
- signal: `surviving_mutant` · recurrence: 1 feature(s) · scope: `tests` · harmful: 0
- features: isolamento-entre-usuarios
- evidence: M13 core/fields.py:42 (test_campo.py:96) (tests)
- last seen: 2026-09-27T19:26:59Z

### L-008 - State whether server-side operations that copy or batch-update already-linked records must re-check the ownership of the relations they carry
- signal: `spec_precision_gap` · recurrence: 1 feature(s) · scope: `spec` · harmful: 0
- features: isolamento-entre-usuarios
- evidence: spec-precision gap 3: accounts/services.py:132, transactions/serializers.py:291, budgets/views.py:100 (spec) (+2 more)
- last seen: 2026-09-27T20:27:25Z

### L-009 - When auditing owner isolation, include reports and exports that render related-object names through the user's own records, not only serializers
- signal: `ac_gap` · recurrence: 1 feature(s) · scope: `reports-exports` · harmful: 0
- features: isolamento-entre-usuarios
- evidence: ISOL-15 reports/services.py:396, data_exchange/services.py:524 (sonda S1, rodada 3) (reports-exports) (+1 more)
- last seen: 2026-09-27T20:27:24Z

### L-010 - Forge cross-owner fixtures with every relation pointing at the victim's objects so an owner filter cannot be swapped for a relation filter unnoticed
- signal: `surviving_mutant` · recurrence: 1 feature(s) · scope: `tests` · harmful: 0
- features: isolamento-entre-usuarios
- evidence: N03 accounts/services.py:135 (test_pagamento_fatura.py:27) (tests) (+1 more)
- last seen: 2026-09-27T20:27:25Z

### L-011 - When code adds a SPEC_DEVIATION, pin its full documented response (status, code and side effects) in the test, not only the absence of the forbidden outcome
- signal: `spec_deviation` · recurrence: 1 feature(s) · scope: `tests` · harmful: 0
- features: autenticacao
- evidence: SPEC_DEVIATION api/views.py:151; tests/autenticacao/test_verificacao.py:61 (tests)
- last seen: 2026-09-28T21:22:00Z

### L-012 - When an AC lists several triggers for one outcome, give each trigger its own test of the full outcome, including cross-tab side effects
- signal: `ac_gap` · recurrence: 1 feature(s) · scope: `frontend-session` · harmful: 0
- features: sessao
- evidence: SESSAO-14 fluxar-frontend src/contexts/auth-context.tsx:104 (frontend-session) (+1 more)
- last seen: 2026-10-01T01:41:57Z

### L-013 - State which UI layer shows a required error message when the failure can happen both at startup and in the middle of use
- signal: `spec_precision_gap` · recurrence: 1 feature(s) · scope: `spec` · harmful: 0
- features: sessao
- evidence: SESSAO-12 fluxar-frontend tests/sessao/auth-context.test.tsx:146 (spec)
- last seen: 2026-10-01T01:30:08Z

### L-014 - When two time limits chain across client polling and server caching, state whether the user-facing limit is end to end
- signal: `spec_precision_gap` · recurrence: 1 feature(s) · scope: `spec` · harmful: 0
- features: sessao
- evidence: SESSAO-22 with SESSAO-24 core/manutencao.py:13 (spec)
- last seen: 2026-10-01T01:30:09Z

### L-015 - State whether detecting a reused rotating credential revokes only that token or the whole session family
- signal: `spec_precision_gap` · recurrence: 1 feature(s) · scope: `spec` · harmful: 0
- features: sessao
- evidence: SESSAO-09 api/sessoes.py:80 (spec)
- last seen: 2026-10-01T01:30:09Z

### L-016 - When a gate rejects requests by role, decide in the spec what status an expired or revoked token gets so clients can still renew
- signal: `spec_deviation` · recurrence: 1 feature(s) · scope: `middleware` · harmful: 0
- features: sessao
- evidence: SPEC_DEVIATION api/middleware.py:59 (middleware)
- last seen: 2026-10-01T01:30:09Z

### L-017 - When an input rule applies to create and edit alike, say so in the AC so the tests cover the edit path too
- signal: `spec_precision_gap` · recurrence: 1 feature(s) · scope: `spec` · harmful: 0
- features: saldo
- evidence: SALDO-09 transactions/serializers.py:127 (spec)
- last seen: 2026-10-01T09:31:29Z

### L-018 - For each total that must exclude an entity, put an excluded entity of that exact category in the fixture so the filter is exercised
- signal: `ac_gap` · recurrence: 1 feature(s) · scope: `tests` · harmful: 0
- features: saldo
- evidence: SALDO-31 tests/saldo/test_totais.py:57 (tests)
- last seen: 2026-10-01T09:31:29Z

### L-019 - Build frontend test fixtures from the exact values the API returns, such as zero amounts instead of null, so display conditions are exercised at their real boundary
- signal: `surviving_mutant` · recurrence: 1 feature(s) · scope: `frontend-tests` · harmful: 0
- features: planejamento-das-partes
- evidence: F1 ParteDoMes.tsx:86; parte-do-mes.test.tsx:31 (frontend-tests)
- last seen: 2026-11-01T18:12:08Z

### L-020 - When a value can be null in one row type, test the null case on every component that renders it, not only on the aggregate
- signal: `surviving_mutant` · recurrence: 1 feature(s) · scope: `frontend-tests` · harmful: 0
- features: planejamento-das-partes
- evidence: F2 CategoriaDoPlano.tsx:161 (frontend-tests)
- last seen: 2026-11-01T18:12:08Z

### L-021 - For a threshold that falls back to the available count, test a count where the fallback and the fixed threshold differ
- signal: `surviving_mutant` · recurrence: 1 feature(s) · scope: `tests` · harmful: 0
- features: planejamento-das-partes
- evidence: B2 salario/padroes.py:103 (tests)
- last seen: 2026-11-01T18:12:08Z

### L-022 - When a UI picker derives its options from a filtered API payload, check that every item the spec lets the user act on is still reachable
- signal: `ac_gap` · recurrence: 1 feature(s) · scope: `api-contract` · harmful: 0
- features: planejamento-das-partes
- evidence: salario/planejamento.py:343; PlanoDoMes.tsx:174 (PLANO-04, PLANO-09, PLANO-35) (api-contract)
- last seen: 2026-11-01T18:12:09Z

### L-023 - Define in the spec each derived condition such as no history or which card purchases count, instead of leaving it to the implementation
- signal: `spec_precision_gap` · recurrence: 1 feature(s) · scope: `spec` · harmful: 0
- features: planejamento-das-partes
- evidence: PLANO-17, PLANO-20 (validation gaps 7 e 8) (spec)
- last seen: 2026-11-01T18:12:09Z

### L-024 - When a container merges several payload lists into the options it passes to a child form, test that an item from each list appears as an option
- signal: `surviving_mutant` · recurrence: 1 feature(s) · scope: `frontend-tests` · harmful: 0
- features: planejamento-das-partes
- evidence: F4 src/components/salario/PlanoDoMes.tsx:177 (frontend-tests)
- last seen: 2026-11-01T18:47:53Z

### L-025 - Assert the complete set of options a container passes to its child forms, with one item from each source list, not only the item from the newest source
- signal: `surviving_mutant` · recurrence: 1 feature(s) · scope: `frontend-tests` · harmful: 0
- features: planejamento-das-partes
- evidence: validation.md iteração 3: mutantes F8 e F9 (PlanoDoMes.tsx:175, :176) (frontend-tests)
- last seen: 2026-11-01T19:24:41Z

## Quarantined (failed when applied - ignore)

A confirmed lesson that recurred alongside failure. Kept for the maintainer to review.

_none_
