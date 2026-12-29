///|
fn contracts() -> Json {
  let old = example("old")
  let next = example("new")
  let bad = example("consumer-first")
  let good = example("camera-first")
  let outage = call(old, next, bad, 1)
  for
    key in [
      "first_failure", "first_new_failure", "first_qos_mismatch", "first_required_loss",
    ] {
    expect(outage, key, 1)
  }
  expect(outage, "steps.0.active_versions", {
    "camera": "old",
    "consumer": "old",
  })
  expect(outage, "steps.1.active_versions", {
    "camera": "old",
    "consumer": "new",
  })
  expect(outage, "steps.2.active_versions", {
    "camera": "new",
    "consumer": "new",
  })
  let stages = items(outage, "steps")
  guard stages.map(fn(s) { string_field(s, "required.0.status") }) ==
    ["matched", "unavailable", "matched"] else {
    abort("unexpected loss window")
  }
  let issue = field(stages[1], "issues.0")
  expect(issue, "topic", "/demo/scan")
  expect(issue, "policy", "reliability")
  expect(issue, "offered", "BEST_EFFORT")
  expect(issue, "requested", "RELIABLE")
  expect(issue, "publisher.version", "old")
  expect(issue, "subscription.version", "new")
  guard call(old, next, bad, 1).equal(outage) else { abort("unstable check") }
  contains(
    json_text(call(old, next, bad, 1, mode="text")),
    "First new failure: S1",
  )
  let safe = call(old, next, good, 0)
  for key in ["first_failure", "first_new_failure", "first_unknown"] {
    expect(safe, key, Json::null())
  }
  let proposed = call(old, next, bad, 0, op="suggest")
  expect(proposed, "recommended_plan.steps", ["camera", "consumer"])
  expect(proposed, "replayed.exit_code", 0)
  expect(proposed, "replayed.first_failure", Json::null())
  ignore(call(old, next, field(proposed, "recommended_plan"), 0))
  guard call(old, next, bad, 0, op="suggest").equal(proposed) else {
    abort("unstable suggestion")
  }
  profile_pairs(old, bad)
  different_baselines(old, next, bad, good)
  continuity(old, next, bad, good)
  missing_types(old, next, good)
  reject_bad_inputs(old, next, good)
  search_limits(old, next, bad)
  let (matched, changed) = observations(old, next, good, bad)
  stage_checks(old, next, bad, good)
  {
    "schema": "ros2-qos-offline-acceptance/v1",
    "status": "pass",
    "oracle": "explicit independent expectations; no live ROS in this suite",
    "explicit_profile_pairs": 16,
    "scaling": scaling_checks(),
    "live_gate": live_delivery(),
    "live_set": grouped_delivery(),
    "recovery": recovery_checks(),
    "sources": source_checks(),
    "updates": update_checks(),
    "temperature": temperature_checks(),
    "deadline": deadline_checks(),
    "guarded_replay": guarded_archive(),
    "ros2cli": wave_archive(),
    "history": history_checks(),
    "order_matrix": order_matrix(),
    "restart_matrix": restart_matrix(),
    "bad_order": outage,
    "good_order": safe,
    "explicit_restart": restart_checks(old, next),
    "comparison": comparison(old, next, good, bad),
    "suggested_order": proposed,
    "unsatisfiable_order": circular_route(old, next, bad, good),
    "matching_observations": matched,
    "captured_drift": changed,
    "publisher_redundancy": independent_writers(old, next, bad),
    "deployment_precedence": constraints(old, next, bad, good),
  }
}

///|
extern "js" fn selection() -> String =
  #| () => process.argv[4] || "all"

///|
fn main {
  let result = match selection() {
    "all" => contracts()
    "orders" => order_matrix()
    "restarts" => restart_matrix()
    "scaling" => scaling_checks()
    "live_gate" => live_delivery()
    "live_set" => grouped_delivery()
    "recovery" => recovery_checks()
    "sources" => source_checks()
    "updates" => update_checks()
    "temperature" => temperature_checks()
    "deadline" => deadline_checks()
    "guarded_replay" => guarded_archive()
    "ros2cli" => wave_archive()
    "history" => history_checks()
    _ => abort("unknown suite")
  }
  println(result.stringify())
}
