# MACD RSI chart-relative technical revision
Preserve trading behavior while preparing chart-relative validation for the existing EA; M30 is the requested RUN and M15 is future reuse, not execution authority.
Branch: feat/pipeline-closure-report-06; base: ebb18a097c6eb6218a0dc9d3166d8fc12cc2ec17. Delivery: ask-on-risk, focused work-unit commits; runner: .venv/Scripts/python.exe -m pytest.

## Specs

- S1: "¿Autorizás esa revisión técnica, manteniendo exactamente la lógica de trading, para después validar y ejecutar en M30?" — user: "si autorizo y ten en cuenta que luego te puedo pedir correr misma EA perp ahora en 15 minutos timeframe".
- S2: "la misma EA, sin modificarla, en XAUUSD M30, con ajustes y fechas semejantes." Scope clarified by S1: a technical source revision is now authorized; trading rules remain unchanged and the prior immutable publication is preserved.
- S3: "vamos acepto.. lanza el pipeline completo para M30 y leugo cuando termines por completo vamo con la recomendacion para EURUSD!!" Execution still requires valid target preparation and native authority; M15 is not authorized for execution.

## Tasks

- T1 [done] (S1-S2) Allow distinct causal observations of one consistently bound indicator handle without relaxing binding, mutation or duplicate-observation checks; route: delegated; Risk: item 3 (shared authored-dependency contract); commit: pending; checks: RED/GREEN public parser, static contract and observer/instrumentation.
- T2 [in_progress] (S1-S2) Prepare revision 3 source with chart-relative MACD/RSI/ATR, fixed D1 filter and unchanged trading decisions; route: inline; commit: pending; checks: M30/M15/H1 concrete plans, exact probes, unchanged trading-body characterization, previous publication hash.
- T3 [pending] (S1-S3) Verify revision and prerequisites, then execute the authorized XAUUSD M30 native pipeline only when target policy/profile/costs/budgets and external-path access are established; route: inline; commit: pending; checks: native authority and terminal evidence. EURUSD recommendation follows completion or an actionable stop, not an invented performance outcome.

## Log

- L1 Original request: "vamos acepto.. lanza el pipeline completo para M30 y leugo cuando termines por completo vamo con la recomendacion para EURUSD!!"
- L2 User confirmed XAUUSD M30 library rev2, then clarified: "no te me confudas!! puedes urlixar la misma EA ya generada en XAUUSD en timw.frame 30 minutos. urlixar configuraciones semejantes y rqngo de tiempo semejantes.  ya te dicho que si cambiamos alguna variable,  en este caso el time frame, el periodo OoS sera nuevo para la EA h". A new RUN is distinct; reused history is not represented as untouched independent evidence.
- L3 User: "si autorizo y ten en cuenta que luego te puedo pedir correr misma EA perp ahora en 15 minutos timeframe". Approval answers the exact technical-revision proposal quoted in S1; this is behavior-preserving repair, not new trading intent.
- L4 Verified original retained source SHA-256: 2fc2a6fb53ce8cc317211994ec32989b2bdded28b1281530b623ddaf129ed36e, at backend/var/strategy-library/sources/<digest>. Runtime uses _Period through a const tf alias; validation declarations use H1 and repeat the MACD handle for distinct buffers/shifts. Existing relative syntax requires direct _Period context/constructors and currently refuses all repeated handles. Concrete plan resolution only substitutes PERIOD_CURRENT; preview-only relaxation is insufficient.
- L5 Existing dirty program/tests/docs/frontend files are outside this change and must remain untouched. No campaign, native capture, source publication, signer access, terminal access or backtest has occurred. Prior risk/cost/budget declarations are references, not silently granted authority for this RUN. Published source/version records must not be rewritten.
- L6 T1: observed RED (3 valid multi-observation cases failed; 2 rejection controls passed), then GREEN (5 passed); focused file 88 passed; Ruff passed after correcting one unused variable. Parent differential against base helper: eight existing-input cases through declarations, portability, static checks and concrete plan/instrumentation had identical serialized outputs/errors and process exit/stdout/stderr. Initial differential command failed importing test helpers; corrected backend import path, required both probe processes to exit zero, then obtained the comparison above. Independent item-3 verification remains a closure requirement.
- L7 Scope forecast: shared-parser unit about 110 authored lines including this record; technical source/probes about 330, split into separate reviewable commits. No PR/push/merge or active-service restart is authorized. Earlier approved trading behavior is recoverable; this behavior-preserving source repair does not create new trading intent (docs/AUTHOR_INTENT_CONFIRMATION.md).
