///|
fn observations(
  old : Json,
  next : Json,
  good : Json,
  bad : Json,
) -> (Json, Json) {
  fn verify(plan : Json, doc : Json, code : Int32) -> Json {
    call(old, next, plan, code, op="verify", extra={ "observed": doc })
  }
  let observed = example("camera-observed")
  let initial = verify(good, observed, 0)
  expect(initial, "status", "match")
  expect(initial, "first_drift", Json::null())
  let stages = items(observed, "stages").map(fn(stage) {
    put(stage, "snapshot.units.0.endpoints.0.gid", "unrelated-runtime-identity")
  })
  let measured = put(observed, "stages", Json::array(stages))
  let reidentified = verify(good, measured, 0)
  guard !field(initial, "input_sha256.observed").equal(
      field(reidentified, "input_sha256.observed"),
    ) &&
    omit(initial, "input_sha256").equal(omit(reidentified, "input_sha256")) else {
    abort("GID must change input identity but not this verdict")
  }
  let mixed = put(old, "units.1", field(next, "units.1"))
  expect(
    verify(bad, put(measured, "stages.1.snapshot", mixed), 0),
    "status",
    "match",
  )
  let policy = "stages.1.snapshot.units.0.endpoints.0.reliability"
  let changed = verify(good, put(measured, policy, "BEST_EFFORT"), 1)
  expect(changed, "first_drift", 1)
  expect(changed, "stages.1.differences", [
    {
      "severity": "drift",
      "code": "endpoint_changed",
      "unit": "camera",
      "endpoint": "output",
      "field": "reliability",
      "expected": "RELIABLE",
      "observed": "BEST_EFFORT",
    },
  ])
  expect(
    verify(good, put(measured, policy, "SYSTEM_DEFAULT"), 2),
    "first_unknown",
    1,
  )
  let absent = put(measured, "stages.1.snapshot.units.0.endpoints", [])
  expect(
    verify(good, absent, 1),
    "stages.1.differences.0.code",
    "endpoint_missing",
  )
  let incomplete = put(absent, "stages.1.snapshot.complete", false)
  expect(verify(good, incomplete, 2), "first_unknown", 1)
  let drift = put(incomplete, "stages.1.snapshot.environment.domain_id", 85)
  expect(
    verify(good, drift, 1),
    "stages.1.differences.0.code",
    "environment_changed",
  )
  let offline = put(old, "units.0.endpoints", [])
  let paused = put(measured, "stages", [
    stages[0],
    { "index": 1, "snapshot": offline },
    put(stages[1], "index", 2),
    put(stages[2], "index", 3),
  ])
  expect(verify(example("restart-camera"), paused, 0), "status", "match")
  contains(
    json_text(verify(good, put(measured, "stages", [stages[0], stages[1]]), 64)),
    "exactly one",
  )
  contains(
    json_text(verify(good, put(measured, "stages.0.index", 1), 64)),
    "stage index 0",
  )
  (initial, changed)
}

///|
fn stage_checks(old : Json, next : Json, bad : Json, good : Json) -> Unit {
  let initial = call(old, next, bad, 0, op="gate", stage="0", extra={
    "observed": old,
  })
  expect(initial, "stage", 0)
  let partial = put(old, "complete", false)
  let unsure = call(old, next, good, 2, op="gate", stage="0", extra={
    "observed": partial,
  })
  expect(unsure, "graph_status", "unknown")
  expect(unsure, "planned.status", "pass")
  for value in ["-1", "3", "00", "1.5", "256000000000"] {
    rejected(old, next, good, "stage", op="gate", stage=value, extra={
      "observed": old,
    })
  }
  rejected(old, next, good, "missing --stage", op="gate", extra={
    "observed": old,
  })
}

///|
fn comparison(old : Json, next : Json, good : Json, bad : Json) -> Json {
  let result = call(old, next, bad, 1, op="compare", extra={ "against": good })
  expect(result, "preferred", "against")
  expect(result, "first_effect_difference", 1)
  expect(result, "plan.first_new_failure", 1)
  expect(result, "against.first_failure", Json::null())
  expect(
    call(old, next, good, 1, op="compare", extra={ "against": bad }),
    "preferred",
    "plan",
  )
  let tie = call(old, next, good, 0, op="compare", extra={ "against": good })
  expect(tie, "preferred", Json::null())
  expect(tie, "first_effect_difference", Json::null())
  rejected(old, next, good, "same required subscriptions", op="compare", extra={
    "against": put(bad, "required", []),
  })
  rejected(old, next, good, "missing --against", op="compare")
  result
}
