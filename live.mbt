///|
fn integer_field(
  fields : Map[String, Json],
  key : String,
  path : String,
  limit : Int32,
) -> Int32 raise InputError {
  match field(fields, key, path) {
    Number(n, ..) if n >= 1.0 &&
      n <= limit.to_double() &&
      n.to_int().to_double() == n => n.to_int()
    _ => fail(path + "." + key, "expected a positive bounded integer")
  }
}

///|
fn time_field(
  fields : Map[String, Json],
  key : String,
) -> Double? raise InputError {
  match fields.get(key) {
    None | Some(Null) => None
    Some(Number(n, ..)) if n >= 0.0 &&
      n <= 9007199254740991.0 &&
      n.to_int64().to_double() == n => Some(n)
    _ =>
      fail(key, "expected non-negative integer milliseconds since Unix epoch")
  }
}

///|
fn sequences(
  fields : Map[String, Json],
  key : String,
) -> Map[String, Bool]? raise InputError {
  guard fields.get(key) is Some(value) && !(value is Null) else { return None }
  let values = list(value, "window." + key)
  if values.length() > 20000 {
    fail("window." + key, "at most 20000 sequence labels per window")
  }
  let keys = Map([])
  for i, item in values {
    let id = nonempty(item, "window.\{key}[\{i}]")
    keys[id] = true
  }
  Some(keys)
}

///|
/// Verify one time-bounded delivery observation in addition to the graph gate.
/// The caller supplies a trusted current time and the digest of the exact snapshot bytes.
pub fn live_gate(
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
  let rules = object(parse_document(criteria_text, "criteria"), "criteria")
  check_schema(rules, "ros2-qos-criteria/v1", "criteria")
  keys_allowed(
    rules,
    [
      "schema", "batch", "unit", "endpoint", "max_age_ms", "minimum", "min_percent",
    ],
    "criteria",
  )
  let batch = required_text(rules, "batch", "criteria")
  let plan = parse_plan(plan_text)
  let obs = object(parse_document(observed_text, "observed"), "observed")
  let sample = object(parse_document(window_text, "window"), "window")
  check_schema(sample, "ros2-qos-window/v1", "window")
  delivery_report(
    graph, plan, obs, stage, rules, sample, batch, observed_sha256, now_ms,
  )
}

///|
fn delivery_report(
  graph : Report,
  plan : Plan,
  obs : Map[String, Json],
  stage : Int32,
  rules : Map[String, Json],
  sample : Map[String, Json],
  batch : String,
  observed_sha256 : String,
  now_ms : Double,
) -> Report raise InputError {
  let unit = required_text(rules, "unit", "criteria")
  let endpoint = required_text(rules, "endpoint", "criteria")
  let maximum = integer_field(rules, "max_age_ms", "criteria", 86400000).to_double()
  let minimum = integer_field(rules, "minimum", "criteria", 20000)
  let percent = integer_field(rules, "min_percent", "criteria", 100)
  guard first_where(plan.required, fn(r) {
      r.unit == unit && r.endpoint == endpoint
    })
    is Some(need) else {
    fail("criteria", "select one required subscription in the plan")
  }
  keys_allowed(
    sample,
    [
      "schema", "batch", "unit", "endpoint", "stage", "observed_sha256", "start_ms",
      "end_ms", "sent", "received", "sources",
    ],
    "window",
  )
  let captured = time_field(obs, "captured_ms")
  let start = time_field(sample, "start_ms")
  let end = time_field(sample, "end_ms")
  let sent = sequences(sample, "sent")
  let received = sequences(sample, "received")
  let mut reason = if optional_text(obs, "batch", "observed") != Some(batch) ||
    optional_text(sample, "batch", "window") != Some(batch) {
    "batch_mismatch"
  } else if optional_text(sample, "unit", "window") != Some(unit) ||
    optional_text(sample, "endpoint", "window") != Some(endpoint) ||
    !(sample.get("stage") is Some(Number(stage_n, ..)) &&
    stage_n == stage.to_double()) ||
    observed_sha256.length() != 64 ||
    optional_text(sample, "observed_sha256", "window") != Some(observed_sha256) {
    "unbound_window"
  } else if captured is Some(c) && start is Some(a) && end is Some(b) {
    if !(c <= a && a < b && b <= now_ms && now_ms - c <= maximum) {
      "expired_or_invalid_time"
    } else if sample.contains("sources") {
      "by_source"
    } else if need.min_publisher_units > 1 {
      "missing_sources"
    } else if sent is None || received is None {
      "missing_sequences"
    } else {
      "current"
    }
  } else {
    "missing_time"
  }
  let mut fresh = 0
  let mut total = sent.map(fn(s) { s.length() }).unwrap_or(0)
  let mut delivery = "unknown"
  let mut has_new : Bool? = None
  let mut details : Array[Json] = []
  if reason == "by_source" && start is Some(a) {
    if sent is Some(_) || received is Some(_) {
      fail("sources", "do not mix aggregate and per-source observations")
    }
    let (status, n, hits, rows) = source_counts(
      list(field(sample, "sources", "window"), "sources"),
      decode_snapshot(Json::object(obs), "observed"),
      need,
      stage,
      a,
      minimum,
      percent,
    )
    details = rows
    total = n
    fresh = hits
    reason = status
    if status == "current" || status == "source_shortfall" {
      delivery = if status == "current" { "pass" } else { "fail" }
      has_new = Some(fresh > 0)
    }
  } else if reason == "current" && sent is Some(tx) && received is Some(rx) {
    for id, _ in rx {
      if tx.contains(id) {
        fresh += 1
      }
    }
    has_new = Some(fresh > 0)
    delivery = if fresh >= minimum && fresh * 100 >= total * percent {
      "pass"
    } else {
      "fail"
    }
  }
  let code = if graph.code == 1 || delivery == "fail" {
    1
  } else if graph.code == 2 || delivery == "unknown" {
    2
  } else {
    0
  }
  {
    code,
    summary: graph.summary +
    "Delivery \{unit}/\{endpoint}: \{delivery} (\{reason}, \{fresh}/\{total} unique)\n",
    data: Json::object({
      "schema": @json.to_json("ros2-qos-live-gate/v1"),
      "tool_version": @json.to_json(version),
      "stage": @json.to_json(stage),
      "batch": @json.to_json(batch),
      "unit": @json.to_json(unit),
      "endpoint": @json.to_json(endpoint),
      "status": @json.to_json(verdict(code)),
      "exit_code": @json.to_json(code),
      "graph_status": lookup(graph.data, "graph_status"),
      "gate": graph.data,
      "evidence": @json.to_json(reason),
      "new_message": nullable(has_new),
      "sent_unique": if reason == "current" || reason == "source_shortfall" {
        @json.to_json(total)
      } else {
        @json.null
      },
      "received_unique": if reason == "current" || reason == "source_shortfall" {
        @json.to_json(fresh)
      } else {
        @json.null
      },
      "sources": Json::array(details),
      "delivery_status": @json.to_json(delivery),
      "minimum": @json.to_json(minimum),
      "min_percent": @json.to_json(percent),
    }),
  }
}
