///|
/// Recount independent active publishers from the two raw receive counters.
fn active_sources(sample : Json) -> Array[String] {
  let tx = object_copy(field(sample, "sent"))
  let rx = object_copy(field(sample, "received"))
  guard tx.length() == 2 && rx.length() == 2 else {
    abort("two temperature sources expected")
  }
  let active = []
  for key in ["left", "right"] {
    let sent = timestamp(sample, "sent." + key)
    let count = timestamp(sample, "received." + key)
    guard count >= 0.0 && sent >= count else { abort("invalid receive counts") }
    if count > 0.0 {
      active.push(key)
    }
  }
  active
}

///|
fn temperature_checks() -> Json {
  let data = evidence("temperature-v0.0.14")
  expect(data, "status", "pass")
  expect(data, "source_stage_checks", 24)
  let recorded = example("temperature/original-observed")
  let old = field(recorded, "stages.0.snapshot")
  let next = field(recorded, "stages.5.snapshot")
  let plan = example("temperature/original-plan")
  let advice = proposal(old, next, plan, 0)
  let fixed = field(advice, "recommended_plan")
  expect(advice, "recommended_plan", example("temperature/recommended-plan"))
  let counts = Map([])
  for
    (name, current, code) in [("original", plan, 1), ("recommended", fixed, 0)] {
    let report = call(old, next, current, code)
    let loss = if code == 1 { @json.to_json(2) } else { Json::null() }
    expect(report, "first_required_loss", loss)
    let observed = example("temperature/" + name + "-observed")
    let match_result = call(old, next, current, 0, op="verify", extra={
      "observed": observed,
    })
    expect(match_result, "status", "match")
    let samples = items(data, name)
    let steps = items(report, "steps")
    guard steps.length() == 6 && samples.length() == 6 else {
      abort("expected six stages")
    }
    let active = []
    for i, sample in samples {
      let step = steps[i]
      expect(sample, "index", field(step, "index"))
      let writers = active_sources(sample)
      expect(
        step,
        "required.0.confirmed_publisher_units",
        @json.to_json(writers),
      )
      active.push(writers.length())
    }
    counts[name] = @json.to_json(active)
    let stage = field(observed, "stages.2.snapshot")
    let gate = call(old, next, fixed, code, op="gate", stage="2", extra={
      "observed": stage,
    })
    expect(
      gate,
      "graph_status",
      if code == 1 {
        Json::string("drift")
      } else {
        Json::string("match")
      },
    )
  }
  let summary = Json::object(counts)
  expect(summary, "original", [2, 1, 0, 1, 2, 2])
  expect(summary, "recommended", [2, 1, 2, 1, 2, 2])
  let strict = put(plan, "required.0.min_publisher_units", 2)
  expect(
    proposal(old, next, strict, 1),
    "reason",
    "no_order_without_known_failure",
  )
  summary
}

///|
extern "js" fn input_record() -> String =
  #| () => process.argv[5] ? process.getBuiltinModule('node:fs').readFileSync(process.argv[5], 'utf8') : ''

///|
fn deadline_checks() -> Json {
  let raw = input_record()
  let data = if raw == "" {
    evidence("deadline-v0.0.16")
  } else {
    parse_doc(raw)
  }
  let runs = items(data, "runs")
  guard runs.length() == 6 else { abort("expected six deadline runs") }
  let unique = Map([])
  for row in runs {
    let order = strings(row, "order")
    guard order == ["rx", "tx"] || order == ["tx", "rx"] else {
      abort("unknown deadline order")
    }
    let rep = timestamp(row, "repetition")
    guard rep == 1.0 || rep == 2.0 || rep == 3.0 else {
      abort("invalid repetition")
    }
    let key = (order[0], rep.to_int())
    guard !unique.contains(key) else { abort("duplicate deadline trial") }
    unique[key] = true
    let wrong = order[0] == "rx"
    let plan : Json = {
      "schema": "ros2-qos-plan/v1",
      "steps": @json.to_json(order),
      "required": [{ "unit": "rx", "endpoint": "data" }],
    }
    let stages = items(row, "stages")
    guard stages.length() == 3 else { abort("missing deadline stage") }
    let before = field(stages[0], "snapshot")
    let middle = field(stages[1], "snapshot")
    let after = field(stages[2], "snapshot")
    let code = if wrong { 1 } else { 0 }
    let result = call(before, after, plan, code)
    expect(
      result,
      "first_failure",
      if wrong {
        @json.to_json(1)
      } else {
        Json::null()
      },
    )
    let observed : Array[Json] = []
    for i, stage in stages {
      let snap = field(stage, "snapshot")
      let bad = i == 1 && wrong
      for j, unit in ["tx", "rx"] {
        let ns = if order[:i].to_owned().contains(unit) {
          "20000000"
        } else {
          "100000000"
        }
        expect(
          snap,
          "units." + j.to_string() + ".endpoints.0.deadline_ns",
          Json::string(ns),
        )
      }
      expect(stage, "api", Json::string(if bad { "ERROR" } else { "OK" }))
      expect(stage, "matched", @json.to_json(if bad { 0 } else { 1 }))
      expect(stage, "sent", 20)
      expect(stage, "received", @json.to_json(if bad { 0 } else { 20 }))
      expect(
        result,
        "steps." + i.to_string() + ".status",
        Json::string(if bad { "fail" } else { "pass" }),
      )
      observed.push({ "index": @json.to_json(i), "snapshot": snap })
    }
    let bundle : Json = {
      "schema": "ros2-qos-observations/v1",
      "stages": Json::array(observed),
    }
    ignore(
      call(before, after, plan, 0, op="verify", extra={ "observed": bundle }),
    )
    ignore(
      call(before, after, plan, code, op="gate", stage="1", extra={
        "observed": middle,
      }),
    )
    if wrong {
      expect(result, "steps.1.issues.0.policy", "deadline_ns")
      let fixed = field(proposal(before, after, plan, 0), "recommended_plan")
      let names = items(fixed, "steps").map(fn(step) {
        match step {
          String(name) => name
          _ => string_field(step, "unit")
        }
      })
      guard names == ["tx", "rx"] else {
        abort("incorrect deadline recovery order")
      }
      ignore(
        call(before, after, plan, 1, op="compare", extra={ "against": fixed }),
      )
    }
  }
  { "runs": 6, "stages": 18, "mismatches": 3, "compatible": 15 }
}
