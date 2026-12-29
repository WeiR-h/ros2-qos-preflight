///|
/// Time and digests come from the same platform services as an external
/// consumer. The CLI sees an independently serialized copy on disk.
extern "js" fn epoch_ms() -> Double =
  #| () => Date.now()

///|
extern "js" fn digest_text(value : String) -> String =
  #| s => process.getBuiltinModule('node:crypto').createHash('sha256').update(s,'utf8').digest('hex')

///|
fn instant(t : Double) -> Json {
  @json.to_json(t.to_int64().to_double())
}

///|
fn timestamp(doc : Json, path : String) -> Double {
  guard field(doc, path) is Number(n, ..) else {
    abort("invalid number: " + path)
  }
  n
}

///|
fn evidence(name : String) -> Json {
  parse_doc(read_fixture("evidence/" + name))
}

///|
fn live_delivery() -> Json {
  let old = example("old")
  let next = example("new")
  let plan = example("camera-first")
  let rules : Json = {
    "schema": "ros2-qos-criteria/v1",
    "unit": "consumer",
    "endpoint": "input",
    "batch": "test-batch",
    "minimum": 2,
    "min_percent": 75,
    "max_age_ms": 60000,
  }
  let now = epoch_ms()
  let obs = put(
    put(old, "batch", "test-batch"),
    "captured_ms",
    instant(now - 2500.0),
  )
  let sample : Json = {
    "schema": "ros2-qos-window/v1",
    "batch": "test-batch",
    "stage": 0,
    "unit": "consumer",
    "endpoint": "input",
    "sent": ["0", "1", "2", "3"],
    "start_ms": instant(now - 2000.0),
    "end_ms": instant(now - 1000.0),
    "received": ["1", "2", "3", "3", "old"],
  }
  let m : Monitoring = {
    before: old,
    after: next,
    plan,
    observed: obs,
    criteria: rules,
    window: sample,
  }
  let ok = m.probe(0)
  expect(ok, "graph_status", "match")
  expect(ok, "received_unique", 3)
  expect(
    m.probe(1, window=put(sample, "received", ["0", "0", "0"])),
    "received_unique",
    1,
  )
  expect(
    m.probe(1, window=put(sample, "received", ["1", "2"])),
    "new_message",
    true,
  )
  let silent = put(sample, "received", [])
  for row in [silent, put(silent, "sent", []), put(sample, "received", ["old"])] {
    expect(m.probe(1, window=row), "new_message", false)
  }
  expect(
    m.probe(2, window=put(sample, "received", Json::null())),
    "new_message",
    Json::null(),
  )
  expect(
    m.probe(2, window=put(sample, "batch", "obsolete")),
    "evidence",
    "batch_mismatch",
  )
  let expired = put(obs, "captured_ms", instant(now - 90000.0))
  expect(m.probe(2, snapshot=expired), "delivery_status", "unknown")
  expect(
    m.probe(2, window=put(sample, "end_ms", instant(now + 90000.0))),
    "delivery_status",
    "unknown",
  )
  expect(
    m.probe(2, window=put(sample, "stage", 1)),
    "evidence",
    "unbound_window",
  )
  expect(m.probe(2, detached=true), "evidence", "unbound_window")
  for key in ["batch", "captured_ms"] {
    expect(m.probe(2, snapshot=omit(obs, key)), "delivery_status", "unknown")
  }
  let other = put(obs, "units.0.endpoints.0.node", "/other")
  expect(m.probe(1, snapshot=other), "graph_status", "drift")
  contains(
    json_text(m.probe(64, criteria=put(rules, "min_percent", 101))),
    "min_percent",
  )
  contains(
    json_text(m.probe(64, criteria=put(rules, "endpoint", "typo"))),
    "one required",
  )
  contains(
    json_text(m.probe(64, window=put(sample, "sent", [1, 2]))),
    "window.sent",
  )
  let record = field(evidence("nav2-v0.0.19"), "live_gate")
  let tx : Map[String, Bool] = Map([])
  let rx : Map[String, Bool] = Map([])
  for id in strings(record, "window.sent") {
    tx[id] = true
  }
  for id in strings(record, "window.received") {
    if tx.contains(id) {
      rx[id] = true
    }
  }
  expect(record, "report.received_unique", @json.to_json(rx.length()))
  expect(record, "report.sent_unique", @json.to_json(tx.length()))
  expect(record, "report.graph_status", "match")
  {
    "coverage": "fresh, duplicate, insufficient, stale, unbound, future, missing, silent, drift",
    "measured_s4": @json.to_json([rx.length(), tx.length()]),
  }
}

///|
priv struct Monitoring {
  before : Json
  after : Json
  plan : Json
  observed : Json
  criteria : Json
  window : Json
}

///|
fn monitoring() -> Monitoring {
  let old = example("four-unit/old")
  let next = example("four-unit/new")
  let plan = example("four-unit/recommended-plan")
  let now = epoch_ms()
  let observed = put(
    put(old, "batch", "matrix"),
    "captured_ms",
    instant(now - 5000.0),
  )
  let rules : Array[Json] = []
  let routes : Array[Json] = []
  for row in items(plan, "required") {
    let unit = field(row, "unit")
    let port = field(row, "endpoint")
    rules.push({
      "unit": unit,
      "endpoint": port,
      "minimum": 2,
      "min_percent": 90,
      "max_age_ms": 60000,
    })
    routes.push({
      "unit": unit,
      "endpoint": port,
      "sent": ["1", "2"],
      "received": ["1", "2"],
    })
  }
  let criteria : Json = {
    "schema": "ros2-qos-criteria-set/v1",
    "batch": "matrix",
    "rules": Json::array(rules),
  }
  let window : Json = {
    "schema": "ros2-qos-window-set/v1",
    "batch": "matrix",
    "stage": 0,
    "observed_sha256": Json::string(digest_text(observed.stringify())),
    "start_ms": instant(now - 4500.0),
    "end_ms": instant(now - 4000.0),
    "routes": Json::array(routes),
  }
  { before: old, after: next, plan, observed, criteria, window, }
}

///|
fn Monitoring::run(
  self : Monitoring,
  code : Int32,
  window : Json,
  criteria? : Json,
  op~ : String = "live-set",
) -> Json {
  call(self.before, self.after, self.plan, code, op~, stage="0", extra={
    "observed": self.observed,
    "criteria": criteria.unwrap_or(self.criteria),
    "window": window,
  })
}

///|
fn grouped_delivery() -> Json {
  let m = monitoring()
  let w = m.window
  let routes = items(w, "routes")
  let (a, b, c) = (routes[0], routes[1], routes[2])
  let ok = m.run(0, put(w, "routes", [c, b, a]))
  guard items(ok, "routes").length() == 3 else { abort("route count mismatch") }
  let outage = m.run(1, put(w, "routes.1.received", []))
  let gaps = items(outage, "routes").filter(fn(r) {
    string_field(r, "delivery_status") == "fail"
  })
  guard gaps.length() == 1 && string_field(gaps[0], "unit") == "planner" else {
    abort("missed map loss")
  }
  let missing = m.run(2, put(w, "routes", [a, c]))
  expect(missing, "routes.1.evidence", "missing_sequences")
  ignore(m.run(1, put(w, "routes", [put(a, "received", ["1", "1"]), c])))
  for
    unbound in [
      put(w, "batch", "obsolete"),
      put(w, "stage", 1),
      put(
        w, "observed_sha256", "0000000000000000000000000000000000000000000000000000000000000000",
      ),
      put(w, "start_ms", field(w, "end_ms")),
    ] {
    ignore(m.run(2, unbound))
  }
  for
    invalid in [
      put(w, "routes", [a, a, b]),
      put(w, "routes.0.stage", 1),
      put(w, "routes.0.unit", "unexpected"),
    ] {
    ignore(m.run(64, invalid))
  }
  let rules = items(m.criteria, "rules")
  ignore(m.run(64, w, criteria=put(m.criteria, "rules", [rules[0], rules[1]])))
  ignore(m.run(64, w, criteria=append(m.criteria, "rules", rules[0])))
  { "required": 3, "isolated_loss": "planner/map_in", "missing": "unknown" }
}

///|
fn history_window(window : Json, i : Int32, outcome : String) -> Json {
  let start = timestamp(window, "start_ms") + i.to_double() * 600.0
  let routes = []
  for row in items(window, "routes") {
    let map = string_field(row, "unit") == "planner"
    if map && outcome == "?" {
      continue
    }
    let ids = @json.to_json([(2 * i).to_string(), (2 * i + 1).to_string()])
    let rx = if map && outcome == "-" { Json::array([]) } else { ids }
    routes.push(put(put(row, "sent", ids), "received", rx))
  }
  let timed = put(
    put(window, "start_ms", instant(start)),
    "end_ms",
    instant(start + 500.0),
  )
  put(timed, "routes", Json::array(routes))
}

///|
fn recovery_checks() -> Json {
  let m = monitoring()
  fn replay(code : Int32, sequence : String, reuse : Bool) -> Json {
    let windows = []
    for i in 0..<sequence.length() {
      windows.push(
        history_window(
          m.window,
          if reuse {
            0
          } else {
            i
          },
          sequence[i:i + 1].to_owned(),
        ),
      )
    }
    let history : Json = {
      "schema": "ros2-qos-recovery/v1",
      "windows": Json::array(windows),
    }
    m.run(code, history, op="recover")
  }
  for
    (seq, action, streak, code) in [
      ("+", "continue", 1, 0),
      ("-", "recheck", 0, 1),
      ("-+", "recheck", 1, 2),
      ("-++", "continue", 2, 0),
      ("--++", "continue", 2, 0),
      ("-+-+", "review", 1, 2),
      ("-+?+", "review", 1, 2),
      ("----", "review", 0, 1),
      ("?++", "continue", 2, 0),
    ] {
    let report = replay(code, seq, false)
    expect(report, "action", Json::string(action))
    expect(report, "consecutive", @json.to_json(streak))
    expect(report, "retries", @json.to_json(seq.length() - 1))
    guard items(report, "attempts").length() == seq.length() else {
      abort("missing recovery window")
    }
    if seq.has_prefix("-") {
      expect(report, "attempts.0.routes.1.delivery_status", "fail")
    }
  }
  for invalid in ["", "-----", "-++-", "++"] {
    ignore(replay(64, invalid, false))
  }
  ignore(replay(64, "-++", true))
  { "max_retries": 3, "consecutive": 2, "cases": 14 }
}

///|
fn Monitoring::probe(
  self : Monitoring,
  code : Int32,
  snapshot? : Json,
  criteria? : Json,
  window? : Json,
  detached~ : Bool = false,
) -> Json {
  let observed = snapshot.unwrap_or(self.observed)
  let sha = if detached {
    "0000000000000000000000000000000000000000000000000000000000000000"
  } else {
    digest_text(observed.stringify())
  }
  let delivery = put(
    window.unwrap_or(self.window),
    "observed_sha256",
    Json::string(sha),
  )
  call(self.before, self.after, self.plan, code, op="live", stage="0", extra={
    "observed": observed,
    "criteria": criteria.unwrap_or(self.criteria),
    "window": delivery,
  })
}
