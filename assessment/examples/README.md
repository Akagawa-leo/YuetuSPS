# P1 assessment examples

All examples are synthetic fixtures for the offline CLI; none contains field
data or simulation truth.

```sh
python -m assessment.cli --input assessment/examples/snapshot_crack_gap.json --out /tmp/assessment-out
python -m assessment.cli --input assessment/examples/snapshot_fixture_trend.json --out /tmp/assessment-out
python -m assessment.cli --input assessment/examples/snapshot_not_detected_and_review.json --out /tmp/assessment-out
```

- `snapshot_crack_gap.json`: baseline complete coverage vs review `partial`
  coverage, no calibration, no width. Shows guarded raw difference only
  (`trend: null`, `comparable: false`, `status: partial`), never growth.
- `snapshot_fixture_trend.json`: explicitly marked `"fixture": true` with
  configured tolerance and matching calibration id. Only such fixtures produce
  a definitive trend (`length` increase, `width` stable); nothing here is an
  engineering calibration or formal conclusion.
- `snapshot_not_detected_and_review.json`: review day has a completed task with
  confirmed coverage/valid inference and no archive observation (verified
  `not_detected`, not repair) plus an unassigned `review` observation in the
  pending-review list (`status: needs_review`).

Unity B-side archive mode (explicit experiment/archive/dates, source inference
only) additionally accepts `--archive-store`, `--experiment`, `--archive`,
`--baseline-day`, `--review-day` and optional `--tasks-dir`; see
`assessment/archive_adapter.py`.
