///|
/// A missing request cannot prove either an outage or successful recovery.
fn map_delivery(
  policy : Map[String, Json],
  window : Map[String, Json],
  update : Json?,
  rules : Map[(String, String), Map[String, Json]],
) -> (Int32, String) raise InputError {
  keys_allowed(
    policy,
    ["unit", "endpoint", "expected", "deadline_ms", "path"],
    "map",
  )
  let target = (
    required_text(policy, "unit", "map"),
    required_text(policy, "endpoint", "map"),
  )
  guard rules.contains(target) else {
    fail("map", "expected a required subscription")
  }
  let expected = required_text(policy, "expected", "map")
  let limit = integer_field(policy, "deadline_ms", "map", 86400000).to_double()
  let routes = list(field(window, "routes", "window"), "routes")
  let mut sample = Map([])
  for item in routes {
    let row = object(item, "route")
    if (
        required_text(row, "unit", "route"),
        required_text(row, "endpoint", "route"),
      ) ==
      target {
      sample = row
    }
  }
  guard update is Some(value) else { return (2, "missing_update") }
  let u = object(value, "update")
  keys_allowed(
    u,
    ["request", "requested_ms", "event", "received_ms", "content", "planning"],
    "update",
  )
  if u.get("request") is Some(Null) {
    keys_allowed(u, ["request"], "update")
    // Empty arrays are not a failed periodic stream when no update was due.
    if sequences(sample, "sent") is Some(ids) &&
      ids.is_empty() &&
      sequences(sample, "received") is Some(got) &&
      got.is_empty() {
      sample.remove("sent")
      sample.remove("received")
    }
    return (2, "no_request")
  }
  guard u.get("request") is Some(String(id)) &&
    id.length() > 0 &&
    time_field(u, "requested_ms") is Some(start) &&
    time_field(window, "start_ms") is Some(a) &&
    time_field(window, "end_ms") is Some(b) &&
    a <= start &&
    start < b else {
    return (2, "unbound_request")
  }
  guard sequences(sample, "sent") is Some(sent) &&
    sequences(sample, "received") is Some(got) else {
    return (2, "missing_observation")
  }
  if !sent.contains(id) || !got.contains(id) {
    return if b - start >= limit {
      (1, "not_delivered")
    } else {
      (2, "awaiting_update")
    }
  }
  guard u.get("event") is Some(String(event)) &&
    event == id &&
    time_field(u, "received_ms") is Some(at) &&
    start <= at &&
    at <= b &&
    u.get("content") is Some(String(content)) &&
    content.length() > 0 else {
    return (2, "unbound_delivery")
  }
  if at - start > limit {
    return (1, "late_update")
  }
  if content != expected {
    return (1, "wrong_content")
  }
  (0, "current")
}

///|
fn merge_update(
  transport : Report,
  status : Int32,
  reason : String,
) -> Report raise InputError {
  let code = if transport.code == 1 || status == 1 {
    1
  } else if transport.code == 2 || status == 2 {
    2
  } else {
    0
  }
  let fields = object(transport.data, "report")
  fields["transport_status"] = Json::string(verdict(transport.code))
  fields["map_status"] = Json::string(verdict(status))
  fields["map_reason"] = Json::string(reason)
  fields["path_status"] = Json::string("disabled")
  fields["status"] = Json::string(verdict(code))
  fields["exit_code"] = @json.to_json(code)
  {
    code,
    summary: transport.summary + "Map: \{reason}\n",
    data: Json::object(fields),
  }
}
