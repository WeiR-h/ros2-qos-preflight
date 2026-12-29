///|
fn redundant(doc : Json) -> Json {
  let writer = field(doc, "units.0.endpoints.0")
  let duplicate = put(
    put(writer, "id", "duplicate_writer"),
    "gid",
    Json::null(),
  )
  let other = put(put(writer, "node", "/backup"), "gid", Json::null())
  let both = append(doc, "units.0.endpoints", duplicate)
  append(both, "units", { "id": "backup", "endpoints": [other] })
}

///|
fn identity_checks(old : Json, next : Json, restart : Json) -> Unit {
  let camera = "units.0.endpoints.0.gid"
  let backup_id = "units.2.endpoints.0.gid"
  let before = put(
    put(old, camera, "a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1"),
    backup_id,
    "b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2",
  )
  let after = put(
    put(next, camera, "a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1"),
    backup_id,
    "c3c3c3c3c3c3c3c3c3c3c3c3c3c3c3c3",
  )
  for s in items(call(before, after, restart, 1), "steps") {
    expect(s, "required.0.identity_evidence", "distinct_gids")
  }
  let same_gid = put(before, backup_id, "A1A1A1A1A1A1A1A1A1A1A1A1A1A1A1A1")
  let message = json_text(call(same_gid, after, restart, 64))
  contains(message, "old.units[0].endpoints[0].gid")
  contains(message, "old.units[2].endpoints[0].gid")
  let empty = put(before, backup_id, "00000000000000000000000000000000")
  expect(
    call(empty, after, restart, 1),
    "steps.0.required.0.identity_evidence",
    "logical_units",
  )
  rejected(put(before, backup_id, ""), after, restart, ".gid")
}

///|
fn independent_writers(old : Json, next : Json, bad : Json) -> Json {
  let a = redundant(old)
  let b = redundant(next)
  let need = field(bad, "required.0")
  guard object_copy(need).get("publisher_unit") is None else {
    abort("expected unpinned input")
  }
  let both = put(need, "min_publisher_units", 2)
  let restart : Json = {
    "schema": "ros2-qos-plan/v2",
    "required": [both],
    "steps": [
      { "kind": "stop", "unit": "backup" },
      { "kind": "start", "unit": "backup" },
      { "kind": "replace", "unit": "camera" },
      { "kind": "replace", "unit": "consumer" },
    ],
  }
  let report = call(a, b, restart, 1)
  let required = put(restart, "objective", "required")
  let check = call(a, b, required, 1)
  expect(check, "first_required_loss", 1)
  expect(check, "steps.1.action.kind", "stop")
  expect(
    call(a, b, required, 1, op="suggest"),
    "recommended_plan",
    Json::null(),
  )
  expect(report, "first_required_loss", 1)
  expect(report, "steps.0.required.0.identity_evidence", "logical_units")
  identity_checks(a, b, restart)
  expect(report, "steps.0.required.0.confirmed_publisher_units", [
    "backup", "camera",
  ])
  expect(report, "steps.1.required.0.matched_publishers", 2)
  expect(report, "steps.1.required.0.confirmed_publisher_units", ["camera"])
  expect(report, "steps.1.required.0.status", "unavailable")
  expect(report, "steps.2.required.0.status", "matched")
  contains(
    json_text(call(a, b, restart, 1, mode="zh")),
    "独立来源不足，已确认 1/2",
  )
  let one = put(restart, "required", [need])
  contains(json_text(call(a, b, one, 0, mode="zh")), "通过")
  expect(call(a, b, one, 0), "first_required_loss", Json::null())
  let single = put(bad, "steps", ["consumer", "camera", "backup"])
  let reliable = put(a, "units.2.endpoints.0.reliability", "RELIABLE")
  let msg = json_text(call(reliable, b, single, 1, mode="zh"))
  for phrase in ["单路冲突", "订阅仍可用", "1/1"] {
    contains(msg, phrase)
  }
  let uncertain = put(a, "units.2.endpoints.0.reliability", "UNKNOWN")
  let alternate = put(
    put(bad, "steps", ["camera", "backup", "consumer"]),
    "required",
    [both],
  )
  let unresolved = call(uncertain, b, alternate, 2)
  expect(unresolved, "steps.0.required.0.unresolved_publisher_units", ["backup"])
  expect(unresolved, "first_required_loss", Json::null())
  contains(
    json_text(call(uncertain, b, alternate, 2, mode="zh")),
    "证据不足",
  )
  let key = "required.0.min_publisher_units"
  expect(
    call(uncertain, b, put(alternate, key, 3), 1),
    "first_required_loss",
    0,
  )
  let invalid : Array[Json] = [0, 1.5, 129, Json::null()]
  for n in invalid {
    rejected(a, b, put(alternate, key, n), "min_publisher_units")
  }
  rejected(
    a,
    b,
    put(alternate, "required.0.publisher_unit", "camera"),
    "publisher_unit",
  )
  rejected(a, b, alternate, "publisher constraints", op="compare", extra={
    "against": put(alternate, "required", [need]),
  })
  let choice = call(a, b, put(single, "required", [both]), 0, op="suggest")
  let planned = field(choice, "recommended_plan")
  expect(planned, key, 2)
  expect(planned, "steps.2", "consumer")
  expect(call(a, b, planned, 0), "first_required_loss", Json::null())
  let counts = items(report, "steps").map(fn(s) {
    field(s, "required.0.confirmed_publisher_units")
  })
  {
    "backup_restart_first_loss": field(report, "first_required_loss"),
    "confirmed_units_by_stage": Json::array(counts),
    "reordered_units": field(planned, "steps"),
  }
}

///|
fn constraints(a : Json, b : Json, bad : Json, good : Json) -> Json {
  let first : Json = { "before": "camera", "after": "consumer" }
  let second : Json = { "before": "consumer", "after": "camera" }
  rejected(a, b, put(bad, "precedence", [first]), "precedence requires camera")
  expect(call(a, b, put(good, "precedence", [first]), 0), "status", "pass")
  let invalid : Array[Json] = [
    [first, first],
    [put(first, "after", "camera")],
    [put(first, "before", "unknown-unit")],
    [first, second],
  ]
  for rule in invalid {
    rejected(a, b, put(good, "precedence", rule), "precedence")
  }
  let stopped : Json = {
    "schema": "ros2-qos-plan/v2",
    "precedence": [first],
    "steps": [
      { "kind": "stop", "unit": "consumer" },
      { "kind": "replace", "unit": "camera" },
      { "kind": "start", "unit": "consumer" },
    ],
  }
  rejected(a, b, stopped, "precedence requires camera")
  let forced = put(bad, "precedence", [second])
  let blocked = call(a, b, forced, 1, op="suggest")
  expect(blocked, "reason", "no_order_without_known_failure")
  expect(blocked, "recommended_plan", Json::null())
  rejected(a, b, forced, "precedence", op="compare", extra={ "against": bad })
  { "original_order_search_result": field(blocked, "reason") }
}

///|
fn reciprocal(doc : Json) -> Json {
  fn port(endpoint : Json, id : String, direction : String) -> Json {
    put(
      put(
        put(endpoint, "id", Json::string(id)),
        "direction",
        Json::string(direction),
      ),
      "topic",
      "/demo/return",
    )
  }
  let rx = port(field(doc, "units.0.endpoints.0"), "return_in", "subscription")
  let tx = port(field(doc, "units.1.endpoints.0"), "return_out", "publisher")
  append(append(doc, "units.0.endpoints", rx), "units.1.endpoints", tx)
}

///|
fn circular_route(old : Json, next : Json, bad : Json, good : Json) -> Json {
  let a = reciprocal(old)
  let b = reciprocal(next)
  let closed = append(bad, "required", {
    "unit": "camera",
    "endpoint": "return_in",
  })
  for order in [bad, good] {
    let report = call(a, b, put(closed, "steps", field(order, "steps")), 1)
    expect(report, "first_failure", 1)
  }
  let blocked = call(a, b, closed, 1, op="suggest")
  expect(blocked, "status", "blocked")
  expect(blocked, "recommended_plan", Json::null())
  let topics = items(blocked, "examples_of_rejected_states").map(fn(row) {
    string_field(row, "issue.topic")
  })
  guard topics.contains("/demo/scan") &&
    topics.contains("/demo/return") &&
    topics.iter().all(fn(x) { x == "/demo/scan" || x == "/demo/return" }) else {
    abort("missing dependency cycle")
  }
  blocked
}

///|
fn search_limits(old : Json, next : Json, bad : Json) -> Unit {
  rejected(
    old,
    next,
    put(bad, "required", []),
    "at least one required",
    op="suggest",
  )
  let mut wide = bad
  let mut before = old
  let mut after = next
  for i in 0..<9 {
    let name = Json::string("spare-" + i.to_string())
    let aux = put(
      field(old, "units.0.endpoints.0"),
      "node",
      Json::string("/aux_" + i.to_string()),
    )
    let unit : Json = { "id": name, "endpoints": [aux] }
    wide = append(wide, "steps", name)
    before = append(before, "units", unit)
    after = append(after, "units", unit)
  }
  let limited = call(before, after, wide, 2, op="suggest")
  expect(limited, "reason", "unit_limit")
  expect(limited, "recommended_plan", Json::null())
  let mut crowded = old
  for i in 0..<2 {
    let key = "units." + i.to_string() + ".endpoints"
    let ports = items(old, key).copy()
    for k in 0..<249 {
      ports.push(
        put(ports[0], "id", Json::string(i.to_string() + "-" + k.to_string())),
      )
    }
    crowded = put(crowded, key, Json::array(ports))
  }
  let budget = call(crowded, crowded, bad, 2, op="suggest")
  expect(budget, "reason", "pair_budget")
  expect(budget, "metrics.pair_checks", 50000)
}
