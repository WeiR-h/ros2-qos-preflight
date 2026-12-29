///|
/// All four explicit reliability/durability profiles, both directions.
/// Expectations come from the requested/offered partial order, never the CLI.
fn profile_pairs(old : Json, plan : Json) -> Unit {
  let profiles = [
    ("BEST_EFFORT", "VOLATILE"),
    ("RELIABLE", "VOLATILE"),
    ("BEST_EFFORT", "TRANSIENT_LOCAL"),
    ("RELIABLE", "TRANSIENT_LOCAL"),
  ]
  for offered in profiles {
    for requested in profiles {
      let writer = put(
        put(old, "units.0.endpoints.0.reliability", Json::string(offered.0)),
        "units.0.endpoints.0.durability",
        Json::string(offered.1),
      )
      let doc = put(
        put(
          writer,
          "units.1.endpoints.0.reliability",
          Json::string(requested.0),
        ),
        "units.1.endpoints.0.durability",
        Json::string(requested.1),
      )
      let policies = []
      if offered.0 == "BEST_EFFORT" && requested.0 == "RELIABLE" {
        policies.push("reliability")
      }
      if offered.1 == "VOLATILE" && requested.1 == "TRANSIENT_LOCAL" {
        policies.push("durability")
      }
      let report = call(doc, doc, plan, if policies.is_empty() { 0 } else { 1 })
      let hits = items(report, "steps.0.issues").filter(fn(i) {
        string_field(i, "code") == "qos_incompatible"
      })
      let actual = hits.map(fn(i) { string_field(i, "policy") })
      guard actual == policies else {
        abort("incorrect compatibility direction")
      }
      expect(report, "first_new_failure", Json::null())
    }
  }
}

///|
fn missing_types(old : Json, next : Json, good : Json) -> Unit {
  let empty = put(next, "units.0.endpoints", [])
  expect(call(old, empty, good, 1), "first_required_loss", 1)
  expect(
    call(old, put(empty, "complete", false), good, 2),
    "steps.1.required.0.status",
    "unresolved",
  )
  let port = field(next, "units.0.endpoints.0")
  let path = "units.0.endpoints.0"
  let changed = put(next, path + ".message_type", "std_msgs/msg/Int64")
  expect(call(old, changed, good, 1), "first_qos_mismatch", Json::null())
  let absent = put(next, path, omit(port, "type_hash"))
  expect(call(old, absent, good, 2), "first_unknown", 1)
  let zero = put(
    next,
    path + ".type_hash",
    "RIHS01_0000000000000000000000000000000000000000000000000000000000000000",
  )
  expect(call(old, zero, good, 2), "first_unknown", 1)
  let other = put(
    next,
    path + ".type_hash",
    "RIHS01_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
  )
  expect(call(old, other, good, 1), "first_required_loss", 1)
}

///|
fn backup(doc : Json) -> Json {
  let writer = field(doc, "units.0.endpoints.0")
  let port = put(
    put(put(writer, "id", "spare"), "node", "/backup"),
    "reliability",
    "RELIABLE",
  )
  append(doc, "units", { "id": "backup", "endpoints": [port] })
}

///|
fn continuity(old : Json, next : Json, bad : Json, good : Json) -> Unit {
  let plan = put(bad, "steps", ["consumer", "camera", "backup"])
  let before = backup(old)
  let after = backup(next)
  let strict = call(before, after, plan, 1)
  expect(strict, "first_qos_mismatch", 1)
  expect(strict, "first_required_loss", Json::null())
  expect(strict, "steps.1.required.0.matched_publishers", 1)
  let required = put(plan, "objective", "required")
  let assured = call(before, after, required, 0)
  expect(assured, "first_qos_mismatch", 1)
  expect(assured, "first_failure", Json::null())
  expect(assured, "steps.1.issues.0.severity", "advisory")
  contains(
    json_text(call(before, after, required, 0, mode="zh")),
    "单路冲突",
  )
  let route = field(assured, "steps.1.required.0")
  expect(route, "confirmed_publisher_units", ["backup"])
  expect(route, "unavailable_publisher_units", ["camera"])
  let proposal = call(before, after, required, 0, op="suggest")
  expect(proposal, "recommended_plan.objective", "required")
  expect(proposal, "recommended_plan.steps", field(required, "steps"))
  let essential = put(bad, "objective", "required")
  expect(call(old, next, essential, 1), "first_required_loss", 1)
  ignore(call(old, next, put(bad, "objective", "other"), 64))
  ignore(call(old, next, put(essential, "required", []), 64))
  rejected(old, next, good, "objective", op="compare", extra={
    "against": essential,
  })
  ignore(
    call(
      put(old, "complete", false),
      next,
      put(good, "objective", "required"),
      2,
    ),
  )
  let pinned = put(plan, "required.0.publisher_unit", "camera")
  expect(call(before, after, pinned, 1), "first_required_loss", 1)
}

///|
fn different_baselines(
  old : Json,
  next : Json,
  bad : Json,
  good : Json,
) -> Unit {
  let previous = put(old, "units.1.endpoints.0.durability", "TRANSIENT_LOCAL")
  let initial = call(previous, next, good, 1)
  expect(initial, "first_failure", 0)
  expect(initial, "first_new_failure", Json::null())
  let changed = call(previous, next, bad, 1)
  expect(changed, "first_failure", 0)
  expect(changed, "first_new_failure", 1)
  expect(changed, "steps.0.issues.0.policy", "durability")
  expect(changed, "steps.1.issues.0.policy", "reliability")
  let mixed = put(next, "units.1.endpoints.0.durability", "SYSTEM_DEFAULT")
  let unknown = call(old, mixed, good, 2)
  expect(unknown, "first_unknown", 2)
  expect(unknown, "first_failure", Json::null())
  let combined = call(old, mixed, bad, 1)
  expect(combined, "first_unknown", 1)
  expect(combined, "first_failure", 1)
  expect(combined, "steps.1.required.0.status", "unavailable")
  let result = call(old, mixed, good, 2, op="compare", extra={ "against": good })
  expect(result, "preferred", Json::null())
  let proposal = call(old, mixed, good, 2, op="suggest")
  expect(proposal, "reason", "unresolved_qos")
  expect(proposal, "recommended_plan", Json::null())
}

///|
fn reject_bad_inputs(old : Json, next : Json, good : Json) -> Unit {
  rejected(
    old,
    next,
    put(good, "steps", ["camera", "camera"]),
    "duplicate unit",
  )
  rejected(old, next, put(good, "steps", ["camera"]), "every unit")
  rejected(old, put(next, "environment.domain_id", 85), good, "must match")
  rejected(
    old,
    put(next, "environment.rmw", "rmw_zenoh_cpp"),
    good,
    "requires Jazzy",
  )
  rejected("{\"a\":1,\"a\":2}", next, good, "Duplicate key")
  let mut spaces = " "
  for _ in 0..<21 {
    spaces = spaces + spaces
  }
  rejected(Json::string(old.stringify() + spaces), next, good, "2 MiB")
  missing_file()
  rejected(
    old,
    next,
    put(good, "requird", field(good, "required")),
    "unexpected field",
  )
}

///|
fn restart_checks(old : Json, next : Json) -> Json {
  let restart = example("restart-camera")
  let gap = call(old, next, restart, 1)
  expect(gap, "first_required_loss", 1)
  expect(gap, "first_qos_mismatch", Json::null())
  expect(gap, "steps.1.active_versions.camera", "offline")
  expect(gap, "steps.1.action", { "kind": "stop", "unit": "camera" })
  expect(gap, "steps.1.upgraded_unit", Json::null())
  for
    (path, kind) in [
      ("steps.1.introduced", "required_unavailable"),
      ("steps.2.resolved", "required_unavailable"),
    ] {
    let issues = items(gap, path)
    guard issues.length() == 1 else { abort("unexpected issue count") }
    expect(issues[0], "code", Json::string(kind))
  }
  expect(gap, "steps.3.status", "pass")
  let moves = items(restart, "steps")
  rejected(
    old,
    next,
    put(restart, "steps", Json::array(moves[1:].to_owned())),
    "preceding stop",
  )
  rejected(old, next, put(restart, "steps", [moves[0]]), "every unit")
  rejected(old, next, put(restart, "steps.0.typo", true), "unexpected field")
  expect(
    call(old, next, restart, 1, op="suggest"),
    "reason",
    "no_order_without_known_failure",
  )
  gap
}
