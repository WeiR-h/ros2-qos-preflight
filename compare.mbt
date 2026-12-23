///|
fn effect_keys(step : Step) -> Array[String] {
  let keys = step.issues.map(fn(i) {
    Json::array([
      @json.to_json(finding_key(i)),
      nullable(i.offered),
      nullable(i.requested),
    ]).stringify()
  })
  keys.sort()
  keys
}

///|
fn first_effect_difference(left : Array[Step], right : Array[Step]) -> Int32? {
  let shared = if left.length() < right.length() {
    left.length()
  } else {
    right.length()
  }
  for i in 0..<shared {
    if step_status(left[i]) != step_status(right[i]) ||
      left[i].requirements != right[i].requirements ||
      effect_keys(left[i]) != effect_keys(right[i]) {
      return Some(i)
    }
  }
  if left.length() == right.length() {
    None
  } else {
    Some(shared)
  }
}

///|
fn summarize_replay(review : Replay, side : String) -> String {
  let status = verdict(review.report.code)
  let headline = "\{side}: \{status}"
  let phase = if review.first_new_failure is Some(_) {
    review.first_new_failure
  } else {
    review.first_failure
  }
  if phase is Some(index) {
    let incident = first_issue(review.steps[index], "failure")
    let detail = incident.map(explain).unwrap_or("")
    "\{headline} at S\{index}\n  \{detail}\n"
  } else if review.first_unknown is Some(index) {
    "\{headline} at S\{index}\n"
  } else {
    headline + "\n"
  }
}

///|
pub fn compare(
  old_text : String,
  new_text : String,
  plan_text : String,
  against_text : String,
) -> Report raise InputError {
  let old = parse_snapshot(old_text, "old")
  let new = parse_snapshot(new_text, "new")
  let primary = parse_plan(plan_text)
  let alternative = parse_plan(against_text, path="against")
  if primary.required_only != alternative.required_only {
    fail("against.objective", "both plans must use the same objective")
  }
  if primary.required != alternative.required {
    fail(
      "against.required", "both plans must declare the same required subscriptions and publisher constraints",
    )
  }
  if primary.precedence != alternative.precedence {
    fail(
      "against.precedence", "both plans must declare the same precedence constraints",
    )
  }
  let left = replay(old, new, primary, prepare(old, new, primary))
  let right = replay(
    old,
    new,
    alternative,
    prepare(old, new, alternative, path="against"),
  )
  let a = left.report.code
  let b = right.report.code
  let code = if a == 1 || b == 1 { 1 } else if a == 2 || b == 2 { 2 } else { 0 }
  let preference = if a == 0 && b != 0 {
    Some("plan")
  } else if b == 0 && a != 0 {
    Some("against")
  } else {
    None
  }
  let difference = first_effect_difference(left.steps, right.steps)
  let headline = if difference is Some(index) {
    "First difference in findings or required routes: S\{index}\n"
  } else {
    "Both plans have the same reported effects.\n"
  }
  let preferred = preference
    .map(fn(name) { "Plan that passes: " + name + "\n" })
    .unwrap_or("")
  {
    code,
    summary: "ROS 2 QoS plan comparison\n" +
    summarize_replay(left, "plan") +
    summarize_replay(right, "against") +
    headline +
    preferred,
    data: Json::object({
      "schema": @json.to_json("ros2-qos-comparison/v1"),
      "tool_version": @json.to_json(version),
      "status": @json.to_json(verdict(code)),
      "exit_code": @json.to_json(code),
      "preferred": nullable(preference),
      "first_effect_difference": nullable(difference),
      "plan": left.report.data,
      "against": right.report.data,
    }),
  }
}
