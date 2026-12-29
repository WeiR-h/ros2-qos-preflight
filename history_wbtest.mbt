///|
/// Structural tests inject a digest function. The independent CLI tests
/// additionally check the real Node SHA-256 implementation on archived bytes.
fn short_history(
  stages : Array[Json],
  options? : String,
  partial~ : Bool = false,
) -> Report raise {
  let (before, after, plan) = crossed_input(complete=!partial)
  let criteria : Json = {
    "schema": "ros2-qos-criteria-set/v1",
    "batch": "field",
    "rules": [
      {
        "unit": "consumer",
        "endpoint": "input",
        "minimum": 1,
        "min_percent": 90,
        "max_age_ms": 5000,
      },
    ],
  }
  let history : Json = {
    "schema": "ros2-qos-history/v1",
    "criteria": criteria,
    "stages": Json::array(stages),
  }
  audit_history(
    before,
    after,
    plan,
    options.unwrap_or(temporary_writer()),
    history.stringify(),
    fn(_) { "eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee" },
  )
}

///|
fn history_code(
  report : Report,
  code : Int32,
  reason : String,
  index : Int32?,
) -> Unit raise {
  assert_eq(report.code, code)
  guard report.data is Object(doc) else { fail("history", "missing report") }
  assert_true(doc["offline_only"] is True)
  assert_true(doc["reason"] is String(s) && s == reason)
  match index {
    Some(i) => assert_eq(doc["first_problem"].stringify(), i.to_string())
    None => assert_true(doc["first_problem"] is Null)
  }
}

///|
test "a valid plan still needs evidence for S0" {
  let report = short_history([])
  history_code(report, 2, "missing_stage", Some(0))
  assert_true(report.summary_zh().contains("历史证据不足"))
  assert_true(report.summary_zh().contains("S0"))
}

///|
test "absence of an approved source cannot become a historical success" {
  let report = short_history([], options=temporary_writer(capacity=0))
  history_code(report, 1, "no_verified_plan", None)
}

///|
test "a truncated planning search retains an unknown result in the audit" {
  let report = short_history([], options=temporary_writer(max_states=1))
  history_code(report, 2, "no_verified_plan", None)
}

///|
test "a partial endpoint inventory never certifies a history" {
  history_code(short_history([], partial=true), 2, "no_verified_plan", None)
}

///|
test "S0 is always before the first transition action" {
  let action : Json = { "kind": "activate", "unit": "relay", "origin": "relay" }
  history_code(
    short_history([{ "action": action }]),
    1,
    "unexpected_action",
    Some(0),
  )
}

///|
test "clock reversal is not interpreted as zero delivery" {
  let sample : Json = {
    "action": Json::null(),
    "snapshot": "{}",
    "window": { "start_ms": 200, "end_ms": 199 },
  }
  history_code(short_history([sample]), 2, "invalid_chronology", Some(0))
}

///|
test "a snapshot must be bound before its counters can be interpreted" {
  let row : Json = {
    "action": Json::null(),
    "snapshot": "{}",
    "window": { "start_ms": 100, "end_ms": 200, "observed_sha256": "wrong" },
  }
  history_code(short_history([row]), 2, "unbound_snapshot", Some(0))
}

///|
test "origin is checked independently of the logical unit and the writer GID" {
  let owners = { "camera": "camera", "relay": "authorized" }
  let source : Json = { "unit": "relay", "origin": "wrong" }
  let route : Json = { "sources": [source] }
  let (code, reason) = history_origins({ "routes": [route] }, owners)
  assert_eq(code, 1)
  assert_eq(reason, "unexpected_origin")
}

///|
test "a withdrawn source cannot deliver on behalf of the remaining camera" {
  let owners = { "camera": "camera" }
  let source : Json = { "unit": "relay", "origin": "relay" }
  let route : Json = { "sources": [source] }
  let (code, reason) = history_origins({ "routes": [route] }, owners)
  assert_eq(code, 1)
  assert_eq(reason, "inactive_writer")
}

///|
test "aggregate-only evidence cannot prove which writer delivered" {
  let owners = { "camera": "camera" }
  let route : Json = { "sent": ["1"], "received": ["1"] }
  let (code, reason) = history_origins({ "routes": [route] }, owners)
  assert_eq(code, 2)
  assert_eq(reason, "unattributed_delivery")
}

///|
test "coverage distinguishes observed time from the largest unobserved gap" {
  let samples : Array[Json] = [
    { "window_start_ms": 100, "window_end_ms": 240 },
    { "window_start_ms": 250, "window_end_ms": 350 },
    { "window_start_ms": 450, "window_end_ms": 600 },
  ]
  guard history_coverage(samples) is Object(m) else {
    fail("time", "missing coverage")
  }
  assert_eq(m["observed_ms"].stringify(), "390")
  assert_eq(m["between_windows_ms"].stringify(), "110")
  assert_eq(m["largest_gap_ms"].stringify(), "100")
}

///|
test "unmeasured time is computed at the epoch scale with millisecond precision" {
  let samples : Array[Json] = [
    { "window_start_ms": 1798258846847, "window_end_ms": 1798258847046 },
    { "window_start_ms": 1798258847118, "window_end_ms": 1798258847315 },
  ]
  guard history_coverage(samples) is Object(m) else {
    fail("time", "missing coverage")
  }
  assert_eq(m["observed_ms"].stringify(), "396")
  assert_eq(m["between_windows_ms"].stringify(), "72")
}
