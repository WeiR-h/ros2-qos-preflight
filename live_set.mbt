///|
/// Check all required subscriptions in a common observation window.
pub fn live_set(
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
  let graph = gate(old_text, new_text, plan_text, observed_text, stage)
  let plan = parse_plan(plan_text)
  guard !plan.required.is_empty() else {
    fail("plan.required", "live-set needs at least one subscription")
  }
  let rules = object(parse_document(criteria_text, "criteria"), "criteria")
  let check_update = required_text(rules, "schema", "criteria") ==
    "ros2-qos-criteria-set/v2"
  if check_update {
    keys_allowed(rules, ["schema", "batch", "rules", "map"], "criteria")
  } else {
    check_schema(rules, "ros2-qos-criteria-set/v1", "criteria")
    keys_allowed(rules, ["schema", "batch", "rules"], "criteria")
  }
  let batch = required_text(rules, "batch", "criteria")
  let indexed = index_routes(rules, "rules", plan, true)
  let obs = object(parse_document(observed_text, "observed"), "observed")
  let window = object(parse_document(window_text, "window"), "window")
  if check_update {
    let policy = object(field(rules, "map", "criteria"), "map")
    let update = window.get("update")
    window.remove("update")
    let (status, reason) = map_delivery(policy, window, update, indexed)
    let transport = check_set(
      graph, plan, obs, stage, batch, indexed, window, observed_sha256, now_ms,
    )
    let delivery = merge_update(transport, status, reason)
    if policy.get("path") is Some(config) {
      let (path_code, detail) = path_check(
        config,
        update,
        delivery.code,
        window,
      )
      return merge_path(delivery, path_code, detail)
    }
    return delivery
  }
  check_set(
    graph, plan, obs, stage, batch, indexed, window, observed_sha256, now_ms,
  )
}

///|
fn index_routes(
  doc : Map[String, Json],
  field_name : String,
  plan : Plan,
  is_rule : Bool,
) -> Map[(String, String), Map[String, Json]] raise InputError {
  let rows = list(field(doc, field_name, field_name), field_name)
  let result = Map([])
  for item in rows {
    let row = object(item, field_name)
    keys_allowed(
      row,
      if is_rule {
        ["unit", "endpoint", "minimum", "min_percent", "max_age_ms"]
      } else {
        ["unit", "endpoint", "sent", "received", "sources"]
      },
      field_name,
    )
    let unit = required_text(row, "unit", field_name)
    let endpoint = required_text(row, "endpoint", field_name)
    let key = (unit, endpoint)
    if result.contains(key) ||
      !plan.required.any(fn(r) { r.unit == unit && r.endpoint == endpoint }) {
      fail(
        field_name,
        "duplicate or unplanned subscription: \{unit}/\{endpoint}",
      )
    }
    result[key] = row
  }
  if is_rule && result.length() != plan.required.length() {
    fail(field_name, "expected one rule per required subscription")
  }
  result
}

///|
fn check_set(
  graph : Report,
  plan : Plan,
  obs : Map[String, Json],
  stage : Int32,
  batch : String,
  rules : Map[(String, String), Map[String, Json]],
  window : Map[String, Json],
  digest : String,
  now_ms : Double,
) -> Report raise InputError {
  check_schema(window, "ros2-qos-window-set/v1", "window")
  keys_allowed(
    window,
    [
      "schema", "batch", "stage", "observed_sha256", "start_ms", "end_ms", "routes",
    ],
    "window",
  )
  let routes = index_routes(window, "routes", plan, false)
  let details = []
  let mut code = graph.code
  let summary = StringBuilder()
  summary.write_string(graph.summary)
  for need in plan.required {
    let key = (need.unit, need.endpoint)
    let sample = routes.get(key).unwrap_or(Map([]))
    sample["unit"] = Json::string(need.unit)
    sample["endpoint"] = Json::string(need.endpoint)
    for name in ["batch", "stage", "observed_sha256", "start_ms", "end_ms"] {
      sample[name] = window.get(name).unwrap_or(@json.null)
    }
    let report = delivery_report(
      graph,
      plan,
      obs,
      stage,
      rules[key],
      sample,
      batch,
      digest,
      now_ms,
    )
    if report.code == 1 || code == 0 {
      code = report.code
    }
    let row = object(report.data, "report")
    row.remove("gate")
    details.push(report.data)
    summary.write_string(
      "\{need.unit}/\{need.endpoint} \{row["delivery_status"].stringify()} (\{row["evidence"].stringify()})\n",
    )
  }
  {
    code,
    summary: summary.to_string(),
    data: Json::object({
      "schema": Json::string("ros2-qos-live-set/v1"),
      "tool_version": Json::string(version),
      "batch": Json::string(batch),
      "stage": @json.to_json(stage),
      "status": Json::string(verdict(code)),
      "exit_code": @json.to_json(code),
      "gate": graph.data,
      "routes": Json::array(details),
    }),
  }
}
