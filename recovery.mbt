///|
/// Evaluate an append-only history for one snapshot. Only code 0 may advance.
pub fn recover(
  old_text : String,
  new_text : String,
  plan_text : String,
  observed_text : String,
  stage : Int32,
  criteria_text : String,
  window_text : String,
  observed_sha256 : String,
  now_ms : Double,
) -> Report raise InputError {
  let history = object(parse_document(window_text, "history"), "history")
  let strict = required_text(history, "schema", "history") ==
    "ros2-qos-recovery/v2"
  if !strict {
    check_schema(history, "ros2-qos-recovery/v1", "history")
  }
  let seen : Map[(String, String, String), Bool] = Map([])
  keys_allowed(history, ["schema", "windows"], "history")
  let windows = list(field(history, "windows", "history"), "windows")
  guard windows.length() > 0 && windows.length() <= 4 else {
    fail("windows", "expected initial observation and at most three retries")
  }
  let mut streak = 0
  let requests : Map[String, Bool] = Map([])
  let mut last = -1.0
  let mut action = "recheck"
  let mut code = 2
  let attempts = []
  for i, window in windows {
    guard action == "recheck" else {
      fail("windows", "observation after release")
    }
    let fields = object(window, "window")
    guard time_field(fields, "start_ms") is Some(a) &&
      time_field(fields, "end_ms") is Some(b) &&
      a >= last &&
      a < b &&
      b <= now_ms else {
      fail(
        "windows", "expected distinct ordered non-overlapping completed windows",
      )
    }
    last = b
    if fields.get("update") is Some(Object(update)) {
      guard strict else { fail("history", "map updates require v2 history") }
      if update.get("request") is Some(String(id)) {
        if requests.contains(id) {
          fail("windows", "reused map request")
        }
        requests[id] = true
      }
    }
    if strict {
      for row in list(field(fields, "routes", "window"), "routes") {
        let route = object(row, "route")
        let unit = required_text(route, "unit", "route")
        let endpoint = required_text(route, "endpoint", "route")
        if sequences(route, "sent") is Some(ids) {
          for id, _ in ids {
            let key = (unit, endpoint, id)
            if seen.contains(key) {
              fail("windows", "reused sequence for this subscription")
            }
            seen[key] = true
          }
        }
      }
    }
    let result = live_set(
      old_text,
      new_text,
      plan_text,
      observed_text,
      stage,
      criteria_text,
      window.stringify(),
      observed_sha256,
      now_ms,
    )
    attempts.push(result.data)
    if result.code == 0 {
      streak += 1
    } else {
      streak = 0
    }
    if (i == 0 && streak == 1) || streak == 2 {
      action = "continue"
      code = 0
    } else {
      code = if result.code == 1 { 1 } else { 2 }
      if i == 3 {
        action = "review"
      }
    }
  }
  let retries = windows.length() - 1
  {
    code,
    summary: "Stage \{stage}: \{action}, retries \{retries}/3, consecutive passes \{streak}\n",
    data: Json::object({
      "schema": Json::string("ros2-qos-recovery-report/v1"),
      "tool_version": Json::string(version),
      "stage": @json.to_json(stage),
      "exit_code": @json.to_json(code),
      "action": Json::string(action),
      "retries": @json.to_json(retries),
      "consecutive": @json.to_json(streak),
      "attempts": Json::array(attempts),
    }),
  }
}
