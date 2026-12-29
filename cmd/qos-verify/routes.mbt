///|
fn writer_sample(
  unit : String,
  gid : String,
  start : Double,
  count : Int32,
) -> Json {
  let prefix = gid + "@1@0@" + start.to_int64().to_string() + "@"
  let labels = Array::makei(count, fn(i) { prefix + i.to_string() })
  {
    "unit": Json::string(unit),
    "endpoint": "output",
    "origin": Json::string(unit),
    "gid": Json::string(gid),
    "epoch": 1,
    "sent": @json.to_json(labels),
    "received": @json.to_json(labels),
  }
}

///|
/// Ninety-nine messages from the first writer must not cover the second.
fn source_checks() -> Json {
  let left_gid = "11111111111111111111111111111111"
  let right_gid = "22222222222222222222222222222222"
  fn assign(doc : Json) -> Json {
    let a = put(doc, "units.0.endpoints.0.gid", Json::string(left_gid))
    put(a, "units.1.endpoints.0.gid", Json::string(right_gid))
  }
  let old = assign(example("restart/old"))
  let next = assign(example("restart/new"))
  let plan = put(
    example("restart/both-down"),
    "required.0.min_publisher_units",
    2,
  )
  let start = epoch_ms() - 2000.0
  let observed = put(
    put(old, "batch", "two"),
    "captured_ms",
    instant(start - 10.0),
  )
  let rules : Json = {
    "schema": "ros2-qos-criteria-set/v1",
    "batch": "two",
    "rules": [
      {
        "unit": "monitor",
        "endpoint": "input",
        "minimum": 1,
        "min_percent": 90,
        "max_age_ms": 60000,
      },
    ],
  }
  let left = writer_sample("left", left_gid, start, 99)
  let right = writer_sample("right", right_gid, start, 1)
  let sample : Json = { "unit": "monitor", "endpoint": "input" }
  fn probe(code : Int32, route : Json) -> Json {
    let window : Json = {
      "schema": "ros2-qos-window-set/v1",
      "batch": "two",
      "stage": 0,
      "observed_sha256": Json::string(digest_text(observed.stringify())),
      "start_ms": instant(start),
      "end_ms": instant(start + 1000.0),
      "routes": [route],
    }
    let result = call(old, next, plan, code, op="live-set", stage="0", extra={
      "observed": observed,
      "criteria": rules,
      "window": window,
    })
    if code == 64 {
      result
    } else {
      field(result, "routes.0")
    }
  }
  let both = put(sample, "sources", [right, left])
  expect(probe(0, both), "received_unique", 100)
  let gap = put(sample, "sources", [left, put(right, "received", [])])
  let loss = probe(1, gap)
  expect(loss, "received_unique", 99)
  expect(loss, "sources.1.pass", false)
  let tx = items(left, "sent").copy()
  tx.push(field(right, "sent.0"))
  let pooled = put(
    put(sample, "sent", Json::array(tx)),
    "received",
    field(left, "sent"),
  )
  ignore(probe(2, pooled))
  ignore(probe(2, put(sample, "sources", [left])))
  for
    invalid in [
      put(right, "origin", "left"),
      put(right, "gid", Json::string(left_gid)),
      put(right, "epoch", 2),
      put(right, "origin", Json::null()),
    ] {
    ignore(probe(2, put(sample, "sources", [left, invalid])))
  }
  let borrowed = put(right, "received", field(left, "sent"))
  ignore(probe(1, put(sample, "sources", [left, borrowed])))
  ignore(probe(64, put(put(both, "sent", []), "received", [])))
  { "cases": 10, "single_writer_loss": field(loss, "evidence") }
}

///|
/// Map updates have a request identity and a deadline. A quiet static map
/// without a request is distinct from loss after a requested update.
fn update_checks() -> Json {
  let m = monitoring()
  let policy : Json = {
    "unit": "planner",
    "endpoint": "map_in",
    "expected": "B",
    "deadline_ms": 300,
  }
  let rules = put(
    put(m.criteria, "schema", "ros2-qos-criteria-set/v2"),
    "map",
    policy,
  )
  let t = timestamp(m.window, "start_ms")
  let update : Json = {
    "request": "2",
    "requested_ms": instant(t),
    "event": "2",
    "received_ms": instant(t + 200.0),
    "content": "B",
  }
  let w = put(m.window, "update", update)
  let reasons = []
  fn check(
    code : Int32,
    reason : String,
    window : Json,
    criteria : Json,
  ) -> Unit {
    let report = m.run(code, window, criteria~)
    if code != 64 {
      expect(report, "map_reason", Json::string(reason))
      reasons.push(reason)
    }
  }
  check(0, "current", w, rules)
  check(1, "wrong_content", put(w, "update.content", "A"), rules)
  check(
    1,
    "late_update",
    put(w, "update.received_ms", field(w, "end_ms")),
    rules,
  )
  check(2, "unbound_delivery", put(w, "update.event", "other"), rules)
  check(
    2,
    "unbound_request",
    put(w, "update.requested_ms", instant(t - 1.0)),
    rules,
  )
  check(2, "missing_update", m.window, rules)
  let quiet = put(put(w, "routes.1.sent", []), "routes.1.received", [])
  check(
    2,
    "no_request",
    put(quiet, "update", { "request": Json::null() }),
    rules,
  )
  let request : Json = { "request": "2", "requested_ms": instant(t) }
  check(1, "not_delivered", put(quiet, "update", request), rules)
  check(
    2,
    "awaiting_update",
    put(w, "update.request", "3"),
    put(rules, "map.deadline_ms", 900),
  )
  check(64, "", w, put(rules, "map.unit", "none"))
  check(64, "", w, put(rules, "schema", "ros2-qos-criteria-set/v1"))
  @json.to_json(reasons)
}
