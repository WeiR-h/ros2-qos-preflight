///|
/// Audit an individual historical stage against its projected snapshot.
/// Only for offline replay. This uses the end of the record, never a live clock.
pub fn audit_stage(
  expected_text : String,
  plan_text : String,
  observed_text : String,
  stage : Int32,
  criteria_text : String,
  window_text : String,
  observed_sha256 : String,
) -> Report raise InputError {
  guard stage >= 0 else { fail("stage", "expected non-negative stage") }
  let graph = gate(expected_text, expected_text, plan_text, observed_text, 0)
  let plan = parse_plan(plan_text)
  guard !plan.required.is_empty() else {
    fail("plan", "missing required subscription")
  }
  let rules = object(parse_document(criteria_text, "criteria"), "criteria")
  check_schema(rules, "ros2-qos-criteria-set/v1", "criteria")
  keys_allowed(rules, ["schema", "batch", "rules"], "criteria")
  let batch = required_text(rules, "batch", "criteria")
  let obs = object(parse_document(observed_text, "observed"), "observed")
  let window = object(parse_document(window_text, "window"), "window")
  let now = time_field(window, "end_ms").unwrap_or(0.0)
  let result = check_set(
    graph,
    plan,
    obs,
    stage,
    batch,
    index_routes(rules, "rules", plan, true),
    window,
    observed_sha256,
    now,
  )
  let data = object(result.data, "report")
  data["schema"] = Json::string("ros2-qos-stage-audit/v1")
  data["offline_only"] = @json.to_json(true)
  {
    ..result,
    summary: "Historical record only. No live release.\n" + result.summary,
  }
}
