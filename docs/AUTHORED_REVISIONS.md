# Register an authored revision

An authored revision explicitly selects an existing library version's group before source is written. It is not exact-version library reuse: the new source and its validation remain the new design's own. Parent source, evidence and qualification are not inherited.

## Select the parent

Add this optional object to `mission` in a complete runner config, or to `prepare` in a compact config:

```json
"authored_revision": {
  "version_id": "v-parent",
  "expected_manifest_sha256": "<64 lowercase hexadecimal characters>"
}
```

Select the exact version and manifest from verified library evidence. The selector is permitted only in `source_mode: "authored"`; it is separate from the design and campaign bundle. Null, missing or extra selector fields and malformed identities refuse before transport. `source_mode: "library"` uses `library_declaration` for exact-version reuse and refuses `authored_revision`. Omit the selector entirely for legacy authored registration.

The direct native `register_strategy_design` tool accepts the same `authored_revision` object alongside `design`, `design_id`, `campaign_id` and optional `request_id`. The native session resolves the parent and stores an immutable design/campaign binding before source writing. Runner request events retain the submitted selector; the stored binding is the grouping authority. A runner continuation using `resume_existing_registration` cannot supply this selector because that continuation does not currently prove the existing binding.

## Boundary

This registration step does not itself complete catalogue suppression or publication under the existing group. Those consumers require separate integration and verification. A parent selection does not authorize a RUN, bypass native gates, establish qualification, or transfer approval.
