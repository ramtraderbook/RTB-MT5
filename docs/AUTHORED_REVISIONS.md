# Authored revision binding

An authored revision selects an existing library group before its source is written. The selector contains exactly `version_id` and `expected_manifest_sha256`; it does not change the serialized strategy design.

## Integration sequence

1. Parse the explicit selector with `AuthoredRevisionDeclaration.parse()` and resolve it with `prepare_authored_revision()` before writing source. A configured durable authority must authenticate its default, non-pending view even when local history exists.
2. Inside the existing design-draft transaction, bind the prepared record using `AuthoredRevisionRepository.bind()`. An identical replay writes nothing; a conflicting binding refuses.
3. Before consuming a binding, call `verify_stored_authored_revision()` to re-resolve its parent and compare the complete stored group identity. Publication integration must use that group and request new version metadata explicitly.

The binding identifies a group, not the parent source, supported inputs, evidence, qualification, risk policy or approval. These APIs do not publish a revision or install its group into an isolated database. An absent binding on an older schema remains legacy; malformed stored records refuse instead of becoming legacy.
