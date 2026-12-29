///|
/// Rebuild every prefix of the archived observation history. Only the copy
/// submitted to the CLI is shifted. Source times and hashes stay immutable.
fn replay_prefixes(
  old : Json,
  next : Json,
  plan : Json,
  stage : Json,
  index : Int32,
  expected : String,
) -> Int32 {
  expect(stage, "stage", @json.to_json(index))
  let obs = field(stage, "snapshot")
  let history = field(stage, "history")
  let windows = items(history, "windows")
  let decisions = items(stage, "decisions")
  guard !windows.is_empty() && windows.length() == decisions.length() else {
    abort("incomplete recovery history")
  }
  let original = digest_text(obs.stringify(indent=2) + "\n")
  let offset = epoch_ms() -
    timestamp(windows[windows.length() - 1], "end_ms") -
    1000.0
  let fresh = put(
    obs,
    "captured_ms",
    instant(timestamp(obs, "captured_ms") + offset),
  )
  let bound = Json::string(digest_text(fresh.stringify()))
  let prefix = []
  for i, window in windows {
    expect(window, "observed_sha256", Json::string(original))
    let start = timestamp(window, "start_ms") + offset
    let end = timestamp(window, "end_ms") + offset
    let shifted = put(
      put(window, "start_ms", instant(start)),
      "end_ms",
      instant(end),
    )
    prefix.push(put(shifted, "observed_sha256", bound))
    let decision = decisions[i]
    let wanted = if i + 1 == windows.length() { expected } else { "recheck" }
    expect(decision, "action", Json::string(wanted))
    let code = timestamp(decision, "code").to_int()
    let report = call(
      old,
      next,
      plan,
      code,
      op="recover",
      stage=index.to_string(),
      extra={
        "observed": fresh,
        "criteria": field(stage, "criteria"),
        "window": put(history, "windows", Json::array(prefix)),
      },
    )
    expect(report, "action", Json::string(wanted))
    expect(report, "retries", @json.to_json(i))
    let attempts = items(report, "attempts")
    guard attempts.length() == prefix.length() else {
      abort("attempt count changed")
    }
    for j, attempt in attempts {
      let counts : Array[Json] = []
      for route in items(attempt, "routes") {
        counts.push([
          field(route, "unit"),
          field(route, "received_unique"),
          field(route, "sent_unique"),
        ])
      }
      expect(decisions[j], "counts", Json::array(counts))
    }
  }
  windows.length()
}

///|
fn guarded_archive() -> Json {
  let records = evidence("guarded-v0.0.23")
  let old = example("four-unit/old")
  let next = example("four-unit/new")
  let plan = example("four-unit/recommended-plan")
  let mut total = 0
  let mut stages = 0
  for
    (name, count) in [("normal", 5), ("recover", 5), ("gap", 2), ("missing", 2)] {
    let rows = items(records, "cases." + name)
    guard rows.length() == count else {
      abort("missing observed stage in " + name)
    }
    let choices = items(rows[1], "decisions").map(fn(d) {
      string_field(d, "action")
    })
    if name == "recover" && choices != ["recheck", "recheck", "continue"] {
      abort("a single successful recheck cannot release a held upgrade")
    }
    if count == 2 && choices.length() != 4 {
      abort("hold ended before the retry budget")
    }
    for i, row in rows {
      let outcome = if count == 2 && i == 1 { "review" } else { "continue" }
      total += replay_prefixes(old, next, plan, row, i, outcome)
      stages += 1
    }
  }
  guard total == 27 && stages == 14 else { abort("incomplete archive") }
  {
    "cases": 4,
    "stages": @json.to_json(stages),
    "windows": @json.to_json(total),
  }
}

///|
/// Reconstruct the two ROS CLI participants from the original process capture.
/// Verify both rollout orders before looking at the preflight recommendation.
fn wave_archive() -> Json {
  let data = evidence("wave-v0.0.31")
  let cases = items(data, "cases")
  guard cases.length() == 2 else { abort("expected both directions") }
  expect(cases[0], "order", ["tx", "rx"])
  expect(cases[1], "order", ["rx", "tx"])
  let before = field(cases[0], "states.0")
  let after = field(cases[0], "states.2")
  fn snapshot(row : Json, label : String) -> Json {
    let units : Array[Json] = []
    for name in ["tx", "rx"] {
      let port = put(field(row, name), "id", "wave")
      units.push({ "id": Json::string(name), "endpoints": [port] })
    }
    {
      "schema": "ros2-qos-snapshot/v1",
      "environment": field(data, "environment"),
      "complete": true,
      "source": Json::string(label),
      "units": Json::array(units),
    }
  }
  let old = snapshot(before, "initial")
  let next = snapshot(after, "target")
  let plan : Json = {
    "schema": "ros2-qos-plan/v1",
    "steps": field(cases[0], "order"),
    "required": [{ "unit": "rx", "endpoint": "wave", "publisher_unit": "tx" }],
  }
  let counts = []
  for index, trial in cases {
    let order = strings(trial, "order")
    let snapshots = items(trial, "states")
    guard snapshots.length() == 3 else { abort("missing CLI sample") }
    let job = put(plan, "steps", @json.to_json(order))
    let report = call(old, next, job, if index == 0 { 1 } else { 0 })
    expect(
      report,
      "first_required_loss",
      if index == 0 {
        @json.to_json(1)
      } else {
        Json::null()
      },
    )
    let tally : Array[Json] = []
    for n, row in snapshots {
      for name in ["tx", "rx"] {
        let origin = if order[:n].to_owned().contains(name) {
          after
        } else {
          before
        }
        for
          key in [
            "topic", "direction", "message_type", "type_hash", "durability", "reliability",
          ] {
          let path = name + "." + key
          expect(row, path, field(origin, path))
        }
      }
      let tx = timestamp(row, "sent")
      let rx = timestamp(row, "received")
      guard tx > 0.0 &&
        rx >= 0.0 &&
        rx <= tx &&
        (rx == 0.0) == (index == 0 && n == 1) else {
        abort("unexpected receive count for CLI handoff")
      }
      tally.push([field(row, "received"), field(row, "sent")])
    }
    counts.push(Json::array(tally))
  }
  let recommended = proposal(old, next, plan, 0)
  expect(recommended, "recommended_plan.steps", field(cases[1], "order"))
  {
    "counts": Json::array(counts),
    "order": field(cases[1], "order"),
    "package": field(data, "ros2topic"),
  }
}
