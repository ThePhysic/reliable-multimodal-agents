-- Keep pre-upgrade snapshots, including those published before a successful verification.
-- Only snapshots from the final verified lineage become visible through the current API.
LOCK TABLE p8_review, p8_export IN ACCESS EXCLUSIVE MODE;
CREATE TEMP TABLE p8_verified_lineage ON COMMIT DROP AS
SELECT t.task_id, op.operation_id, max(e.created_at) AS verified_at
FROM p8_task t
JOIN p8_operation op ON op.task_id=t.task_id AND op.step_id=t.plan->'steps'->-1->>'id'
JOIN p8_event e ON e.task_id=t.task_id AND e.kind='verification'
    AND e.data->>'step'=op.step_id AND e.data->'verified'='true'::jsonb
WHERE t.status='completed' AND op.status='completed'
    AND op.tool=t.plan->>'verifier' AND op.output->'verified'='true'::jsonb
GROUP BY t.task_id, op.operation_id;

ALTER TABLE p8_review ADD COLUMN source_operation_id text REFERENCES p8_operation(operation_id);
ALTER TABLE p8_export ADD COLUMN source_operation_id text REFERENCES p8_operation(operation_id);

UPDATE p8_review r SET source_operation_id=v.operation_id FROM p8_verified_lineage v
WHERE r.task_id=v.task_id AND r.created_at>=v.verified_at
  AND NOT EXISTS (SELECT 1 FROM p8_review earlier WHERE earlier.task_id=r.task_id
                  AND earlier.created_at<v.verified_at);
UPDATE p8_export x SET source_operation_id=v.operation_id FROM p8_verified_lineage v
WHERE x.task_id=v.task_id AND x.created_at>=v.verified_at AND
  (x.revision=0 OR EXISTS (SELECT 1 FROM p8_review r WHERE r.task_id=x.task_id
                           AND r.revision=x.revision AND r.source_operation_id=v.operation_id));

-- NULL identifies historical records whose source could not be established.
-- New writes must identify their verifier. Older unverifiable rows stay available to auditors.
ALTER TABLE p8_review DROP CONSTRAINT p8_review_pkey;
ALTER TABLE p8_export DROP CONSTRAINT p8_export_pkey;
ALTER TABLE p8_review ADD CONSTRAINT p8_review_requires_source CHECK (source_operation_id IS NOT NULL) NOT VALID;
ALTER TABLE p8_export ADD CONSTRAINT p8_export_requires_source CHECK (source_operation_id IS NOT NULL) NOT VALID;
CREATE UNIQUE INDEX p8_review_operation_revision ON p8_review(task_id, source_operation_id, revision);
CREATE UNIQUE INDEX p8_export_operation_revision ON p8_export(task_id, source_operation_id, revision);
