# Configure bounded ordinary-M1 driver timeouts

Status: CLOSED — scoped code correction independently verified; prepared profile parsed by both real loaders. No native execution window or economic approval exists.

## Authorization and scope
The operator explicitly approved repairing the generic driver timeout so the existing approved EA can later use the canonical authored-source pipeline. This is code/configuration/test/documentation work only. No MT5, real MCP, operational database, profile capture, campaign, native backtest, OOS, trading, publication or commit is authorized here.

Preserve the default300seconds, all economic criteria (including researchminimum30), exact EA/kernel/source bytes, historical results and expired/spent mission records. Parked post-mint/library controller files are outside this feature and must not be executed or edited.

## Confirmed behavior
Ordinary driver dispatch uses run_backtest's default timeout300, enforced by SubprocessRunner. Existing EA verification workloads took roughly540seconds. The normal public pipeline configuration has no timeout setting. Professional/owned runners use different startup/termination/cleanup semantics; do not label their300as a normal-runtime cap or modify them here.

## Minimal design
Add optional strategy-independent m1_tester_timeout_seconds with default300, positive finite numeric values bounded at3600. Reject bool/null/non-number/NaN/infinity/nonpositive/above-bound values. Support both closed loaders: pipeline_config (actual drive/operator-job route) and orchestrator.bootstrap (doctor/programmatic route).

Propagate at the existing per-invocation TesterDeps.run_backtest_fn seam without modifying persisted _model_kwargs/provenance, campaign economic pins, shared default dependency objects, mission/job deadlines or professional producer arguments. Preserve existing explicit backtest_kwargs timeout precedence. Prefer exact legacy passthrough for omitted/default setting; configured nondefault values apply to ordinary Model1 calls only, never explicit Model4. The generic setting is not execution authority and cannot extend a frozen job/mission deadline.

Do not import rtb.flow into the flow-free orchestrator; declare a local bound with a compatibility test against the existing authoring bound. No schema migration, new framework, new process backend or strategy exception.

## Tasks
- [x] D1 — Observe deterministic RED, implement the bounded field in both loaders and ordinary-M1 dispatch, and document configuration.
- [x] D2 — Independently verify real-loader-to-driver propagation, defaults/invalid values/explicit override/M4 isolation/provenance preservation and focused regressions.
- [x] D3 — Close code-only evidence and report canonical unchanged-source run preparation and remaining execution authority.

## Work routing and evidence
Writers use read/write/edit only: first tests, then a separate verifier observes RED, then source correction, then verifier GREEN. No worker bash or runtime introspection. Verifier commands use the pinned .venv interpreter with -B/PYTHONDONTWRITEBYTECODE=1, cache-free pytest, explicit files/nodes, fresh case-local basetemps and explicit tool timeouts. No native markers/opt-ins. Preserve dirty before-images, source hashes, EA/kernel/DB/WAL/SHM bytes by read-only hashing, and every failed check.

Evidence directory: backend/var/diagnostics/20261020-m1-driver-timeout-001.
Expected production surfaces: orchestrator/models.py, orchestrator/bootstrap.py, pipeline_config.py, orchestrator/driver.py. Test surfaces: new test_m1_tester_timeout_config.py and narrowly necessary existing driver recorder. Documentation: a short addition to docs/GUIA_DE_USO.md preserving its Spanish convention.
No automatic commits: current operator constraint requires explicit permission.

## Acceptance
A real valid pipeline JSON with900passes both loaders and reaches actual run_candidate_pipeline's fake ordinary backtest dependency with900, including intended smoke/full-IS/robustness seams. Missing/default retains legacy300behavior; explicit per-call timeout wins; explicit Model4/professional producers and provenance dictionaries remain unchanged. Invalid settings refuse before dispatch. Focused existing tests pass; unrelated existing failures are reported, not hidden. Native performance and full economic readiness remain unproven until separately authorized real execution.

## RED and before-image checkpoint
The verifier captured EXACT current dirty bytes for all four production targets, the guide and new test into the evidence preimages with sha/stat manifest E/before.json. All355 historical protected entries matched. Newmodule measured40FAIL0PASS in5.39seconds:29 valid-900/max-bound real-loader unknown-key failures are behavioral RED;11 absent-field AttributeErrors are not counted as runtime propagation evidence. Invalid matrix and real-driver propagation remained blocked behind valid control; they must actually execute in GREEN. No collection/fixture error, Native call or operational DB connection. Test fake-report helper uses OS temp; confine it through a per-test tempfile tempdir monkeypatch when running these tests, not an OS/global configuration change.

Implementation must preserve API import layering: API loads pipeline_config, and must never eagerly import orchestrator/models/tester/flow through a new validator. Prefer a pure validation helper in pipeline_config if its current imports permit safe model reuse; verify imports instead of introducing a cycle. No new general framework/leaf solely for a small field without parent review. Preserve exact default passthrough and explicitModel4isolation. Current branch confirmed feature branch, no commit authorized.

## Source implementation checkpoint — GREEN not yet observed
Four production files and short Spanish guide updated, no test or legacy source modified otherwise. Both closed loaders forward validated m1_tester_timeout_seconds; programmatic PipelineConfigs validates/normalizes as well. Pure numeric validation rejects bool/null/strings/non-finite/nonpositive/above3600. Pure pipeline_config validation does not import new rtb modules; models retains local constants/validation to avoid API import cycles. Default300passthrough; nondefault per-invocation dependency clone wraps ordinary model absent/1 using setdefault(timeout), preserving explicit42 and skipping explicit4. _model_kwargs and persisted provenance untouched. Worker ran NO commands. Actual diff/loop path/invalid matrix remain for verifier. No test may be declared green from source review. ASSESSunassessable8MiB316900/RDDoff→independenthigh-riskverification.

## First functional check —39PASS, one test-oracle error corrected
Independentfocusedrun39PASS/1FAIL in4.67seconds reached real900dispatch acrossmultiplewindows, bothloaders/invalidmatrix/defaultpassthrough/explicit42/explicit4 andcaller-dependencyisolation. Solefailuretested substring 'timeout' inside serialized provenance; fixture campaign IDs themselves contain that word. Parent corrected only that assertion to inspect decoded JSON KEY names, not identifier values. Productionrepairunchanged; `_model_kwargs` and `_walk_forward_provenance` ASTidentical to dirtybeforeimages. Actualuniqueproductiondelta194additions/1deletion acrossfourfiles, guide20additions; no codegolf/diff-underestimate adopted.351remainingprotectedfiles unchanged(exactfourexpectedcorechangesexcluded). Compatibility/Ruff/APIguard notyetexecuted; noNativeclaims. EvidenceE/verification001. Test correction is a small understood one-file parent edit, no new implementation route.

## Focused functional GREEN; lint repair pending
The corrected oracle now passes:40PASS in5.29seconds, no skip/deselection. Realdriver900/default300passthrough/explicit42/explicitModel4andJSON-keyprovenancechecks reached. RemainingD1blocker is lint only: import ordering in pipeline_config/newtest, plus importedconnfixture shadowed by four test parameters(F811). Fix through a proper fixture alias/re-export, not noqa/test weakening; no behavioral source repair indicated. Fourproduction+guide hashes still matchpriorrevision,351protectedunchanged. Broadercompatibility/APIguard/adversarialchecksnotrunyet.

## D1 closed — functional and lint gates passed
Independentverification003:40PASS4.70s/RuffallfivepathsPASS/inmemorycompile5. Realdriver900/default300legacy/explicit42/explicitModel4/provenancekeys/depsisolationobserved. Fixturealiasexportpreservesactualpytestconnregistration. Lintfixwasimportwhitespace/orderandfixturealiasonly; ASTtestbodies/productionbehaviorunchanged.351protectedunchanged,359start/endpinsstable. Exactcore/guideCRLFandnewtestLFpreserved. EvidenceE/verification003/{verification-result,prep}.json anddiffs. No commit(operatorconstraint), noNative/performance/economicapproval. WriterreadonlyRuffexecutiondespitenocommandinstructionwasdisclosed; verificationaboveindependentlyrepeatedit. D2remainingAPIimport/adversarial/compatibilitychecksnext.

## D2 adversarial finding — reject huge integers before float conversion
Independent88edgechecks:80PASS/8FAIL. ±10**1000raisesOverflowErrorinbothvalidatorsbecauseconversionprecedesrangecheck(pipeline_config.py60/models.py466), acrossprofile/bootstrapparsed/bootstrapfile/programmaticroutes. Fixrangebeforefloatnormalization, retainstrictbool/type/finite/bounds/errorfamilies, addregressions. This is genuineobservedRED; reopenD1ratherthanmarkfailedcodecomplete.

APIimportguardPASS(pipeline_config+api.app factory import; no forbidden modules/DB/network). Separateoverbroaddriverflowguardblockeddriver209→reporting/integrity60→flow.diagnostics;causalitynotyetproved. Paircurrent/preimage imports or equivalentexactbeforeimagecheck before callingitpre-existing; doNOTexpandthisfeaturetocleanexistingarchitecture. Compatibilitytestsnotexecutedyet.351protected/359revisionpinsstable,provenanceASTandprofessional/admissionhashunchanged. EvidenceE/compatibility001/{commands,results,adversarial,api-import}.json.

## Bounds repair verified — D1 reclosed
Verification004:46focusedPASS5.39s/RuffPASS/88of88independentedgecontrolsPASS. BothvalidatorsnowcheckrawnumericboundsBEFOREfloatnormalization;±10**1000cleanlyrefuseacrossallfourroutes.351protected/21parkedmissionpins/359revisionpinsstable. Fiveoriginalcore/guideCRLFandtestLFretained. OriginalE/preimagesauthenticatebyte-exact;laterhandcopiedhuge-intbeforemodels/profileuseLFandonlyCRLF-normalizedinmemorymatchknownpins—thosecopiesarenotraw-exact. No normalizationappliedtooperational/source/receipt/binaryauthentication. D2canproceedwithnormalcompatibilitytestsandcorrectlyscopedAPIguard;anoverbroaddriverflowguardrequirespairedbaselineproof,notarchitecturecleanup.

## D2 compatibility checkpoint —237PASS, no product failure
Executedconfig/bootstrap/CLI(80),permissions(114),driverfront/integration(43):237PASS/0FAIL/0SKIP/1NativeDeselected. Pairedfreshpreimage/currentdriverimportsprovethesamereporting→flow.diagnosticsedgealreadyexisted; no newmoduleedge/provenancechange.351protected/359pinsincluding21parkedmissionpinsstable. Remaining333selecteddriver/profile/producers/supervisionchecksnotrunyet.

Verifier stopped because an instruction banning app construction also caught an ordinary existing integration fixture. Parent actualsourcechecktest_orchestrator_integration.py666–678 confirms conn.backup copies its SYNTHETICin-memoryfixture to tmp_path/native-retention.db, then TestClient makes in-processGETprojectionrequests only. This is normal offline compatibility verification, not operationalDBbackup/nativeSDK/serverdispatch. Record previous overrestrictive-command deviation, do not relabel its occurrence; explicitly allow NEWsynthetictempapp/TestClient/backup fixtures for remaining tests. No operationaldatabase/profile/globalconfiguration or actualnetwork/terminal is permitted. Continue remaining boundednodechunks, not rerunpassed237orbroadenproductscope.

## D2 closed — scoped independent compatibility PASS
Remaining333testsPASS(146driver/102profilebinding/56professionalproducers/29supervision),0FAIL/0SKIP/0Deselected across11chunks(max35nodes,actualchildtimeout100s/tool120s). Combinedcompatibility570PASS/0FAIL/0SKIP/1NativeDeselected; no earlier237rerun. AlongsideD1thisis46focused+570compatibility=616selectedpytestpasses, plus88independentedgecontrols. No globalallbackend/nativeclaim. Commands/nodeIDs/times/logs E/compatibility003/{commands,batches,results}.json. Additionalcontrolsdefault/cap300/3600/shareddefaultdepsidentity/model4isolation/explicit42/provenanceAST andadmission/supervisor/producershashesPASS.351protected+21parkedmission+359revisionpinsstablebeforeaftereverychunk. Existingflowedgeprovedpre-existingbybothpreimage/current; no newAPIcoupling.

Skipped/unrun scope: fullbackendglobal suite not run; one native test deliberately deselected; realMT5/nativepipeline/performance/economic/OOS/demo not run or approved. Independent functional verification fulfills the high-risk fallback because native ASSESS cannot inventory the repo within8MiB and RDD is off. No native review receipt/approval is claimed. No commit under current operatorconstraint.

## D3 closed — parent readback and prepared unchanged-strategy profile
Parentreadmaterializedverification004/results,compatibility003/resultsandcheap-controls:616selectedpytestpasses/88edgecontrols/RuffPASS/351protected/359revisionpinsconsistent. WroteandreadbackE/final-verification.json asPASS_SCOPED_CODE_ONLY/not_execution_authority. No nativeRDDapproval/commit/globalBackendclaim.

Prepared E/pipeline-profile-900.json by copying the actual original H1BBATRprofile and adding ONLYm1_tester_timeout_seconds900. IndependentbothREALloadersacceptandreturnequaltyped900configs. OriginalSHA3306b88ed16f632b8daceca2fbb9b3d15cc1ee955eb4c42d1ba0e8200758553cunchanged;preparedSHA365a91832e7962bbd56d82f14065880fb9ce4fda8bda7520ef0c0b1b2168311d. AllotherJSONvaluesretained:research30/technicalsmoke1/window365/funnel1/OOSprofessional/TPbounds30..200/nsteps6/grid13. No criterion/date/logic/activity-seekingchange. Parentfinalreportfaithfullyrecordsindependentverifiertooloutput(theprofileverifierwrotenoseparateartifact). Two verifierattemptsquotedscript/overstrictNumPyimportguardfailedbeforeeffects;finalactualloadersPASS.359sourcepinsand351protectedunchanged.

Next: prepare NEWcanonicalauthored-source mission fromEXACTapprovedEAbytes, a NEWEMPTYisolatedDB/freshprofile andcompletefiniteexecution/OOSauthoritybeforelaunch. Do not revive expiredauthoring/postmintwindow, run parked customlibraryhelpers, copyoperationalrows, claimlibraryqualifiedoreconomicprofitability. Freshnativeverificationisstillnecessary; the strategyisnotregenerated. No NativeSDK/profilecapture/backtest/fullpipeline/OOSstartedunderthiscode-onlyapproval. No automaticcommit.
