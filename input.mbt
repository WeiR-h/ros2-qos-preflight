///|
pub suberror InputError {
  Invalid(String)
}

///|
pub impl Show for InputError with fn output(self, logger) {
  let Invalid(message) = self
  logger.write_string(message)
}

///|
pub fn InputError::message(self : InputError) -> String {
  let Invalid(message) = self
  message
}

///|
#derive(Eq)
priv struct Environment {
  distro : String
  rmw : String
  domain_id : Int32
  config_id : String
}

///|
priv struct Endpoint {
  id : String
  node : String
  publisher : Bool
  topic : String
  message_type : String
  type_hash : String?
  gid : String?
  reliability : String?
  durability : String?
}

///|
priv struct Snapshot {
  environment : Environment
  source : String
  complete : Bool
  units : Map[String, Array[Endpoint]]
}

///|
priv struct Requirement {
  unit : String
  endpoint : String
  publisher_unit : String?
}

///|
priv struct Plan {
  steps : Array[String]
  required : Array[Requirement]
}

///|
fn[T] fail(path : String, message : String) -> T raise InputError {
  raise Invalid(path + ": " + message)
}

///|
fn object(value : Json, path : String) -> Map[String, Json] raise InputError {
  match value {
    Object(fields) => fields
    _ => fail(path, "expected object")
  }
}

///|
fn list(value : Json, path : String) -> Array[Json] raise InputError {
  match value {
    Array(items) => items
    _ => fail(path, "expected array")
  }
}

///|
fn field(
  fields : Map[String, Json],
  key : String,
  path : String,
) -> Json raise InputError {
  match fields.get(key) {
    Some(value) => value
    None => fail(path + "." + key, "required field is missing")
  }
}

///|
fn nonempty(value : Json, path : String) -> String raise InputError {
  match value {
    String(s) if s.length() > 0 && s.trim().to_owned() == s && s.length() <= 512 => {
      for c in s {
        if c < ' ' || c == '\u007f' {
          return fail(path, "control characters are not permitted")
        }
      }
      s
    }
    _ =>
      fail(path, "expected a non-empty trimmed string of up to 512 characters")
  }
}

///|
fn required_text(
  fields : Map[String, Json],
  key : String,
  path : String,
) -> String raise InputError {
  nonempty(field(fields, key, path), path + "." + key)
}

///|
fn optional_text(
  fields : Map[String, Json],
  key : String,
  path : String,
) -> String? raise InputError {
  match fields.get(key) {
    None | Some(Null) => None
    Some(value) => Some(nonempty(value, path + "." + key))
  }
}

///|
fn parse_document(text : String, path : String) -> Json raise InputError {
  @json.parse(text[:], reject_duplicate_keys=true) catch {
    error => fail(path, error.to_string())
  }
}

///|
fn check_schema(
  fields : Map[String, Json],
  expected : String,
  path : String,
) -> Unit raise InputError {
  if required_text(fields, "schema", path) != expected {
    fail(path + ".schema", "expected " + expected)
  }
}

///|
fn parse_environment(
  value : Json,
  path : String,
) -> Environment raise InputError {
  let fields = object(value, path)
  let distro = required_text(fields, "distro", path)
  let rmw = required_text(fields, "rmw", path)
  let domain_id = match field(fields, "domain_id", path) {
    Number(n, ..) if n >= 0.0 && n <= 232.0 && n.to_int().to_double() == n =>
      n.to_int()
    _ => fail(path + ".domain_id", "expected an integer between 0 and 232")
  }
  if distro != "jazzy" || rmw != "rmw_fastrtps_cpp" {
    fail(path, "requires Jazzy with rmw_fastrtps_cpp")
  }
  {
    distro,
    rmw,
    domain_id,
    config_id: required_text(fields, "config_id", path),
  }
}

///|
fn parse_endpoint(value : Json, path : String) -> Endpoint raise InputError {
  let fields = object(value, path)
  let node = required_text(fields, "node", path)
  let topic = required_text(fields, "topic", path)
  if node == "/" ||
    topic == "/" ||
    !node.has_prefix("/") ||
    !topic.has_prefix("/") {
    fail(path, "node and topic must be fully qualified ROS names")
  }
  let publisher = match required_text(fields, "direction", path) {
    "publisher" => true
    "subscription" => false
    _ => fail(path + ".direction", "expected publisher or subscription")
  }
  {
    id: required_text(fields, "id", path),
    node,
    publisher,
    topic,
    message_type: required_text(fields, "message_type", path),
    type_hash: optional_text(fields, "type_hash", path),
    gid: optional_text(fields, "gid", path),
    reliability: optional_text(fields, "reliability", path),
    durability: optional_text(fields, "durability", path),
  }
}

///|
fn parse_snapshot(text : String, path : String) -> Snapshot raise InputError {
  let fields = object(parse_document(text, path), path)
  check_schema(fields, "ros2-qos-snapshot/v1", path)
  let complete = match field(fields, "complete", path) {
    True => true
    False => false
    _ => fail(path + ".complete", "expected boolean")
  }
  let raw_units = list(field(fields, "units", path), path + ".units")
  if raw_units.is_empty() || raw_units.length() > 128 {
    fail(path + ".units", "expected 1 to 128 deployment units")
  }
  let mut endpoint_count = 0
  let units = Map([])
  for index, value in raw_units {
    let unit_path = "\{path}.units[\{index}]"
    let unit_fields = object(value, unit_path)
    let id = required_text(unit_fields, "id", unit_path)
    if units.contains(id) {
      fail(unit_path + ".id", "duplicate deployment unit " + id)
    }
    let endpoints = []
    let seen : Map[String, Bool] = Map([])
    let values = list(
      field(unit_fields, "endpoints", unit_path),
      unit_path + ".endpoints",
    )
    endpoint_count += values.length()
    if endpoint_count > 512 {
      fail(path, "snapshot exceeds 512 endpoints")
    }
    for index, value in values {
      let endpoint_path = "\{unit_path}.endpoints[\{index}]"
      let endpoint = parse_endpoint(value, endpoint_path)
      if seen.contains(endpoint.id) {
        fail(endpoint_path + ".id", "duplicate endpoint " + endpoint.id)
      }
      seen[endpoint.id] = true
      endpoints.push(endpoint)
    }
    endpoints.sort_by(fn(a, b) { a.id.compare(b.id) })
    units[id] = endpoints
  }
  {
    environment: parse_environment(
      field(fields, "environment", path),
      path + ".environment",
    ),
    source: required_text(fields, "source", path),
    complete,
    units,
  }
}

///|
fn parse_plan(text : String) -> Plan raise InputError {
  let fields = object(parse_document(text, "plan"), "plan")
  check_schema(fields, "ros2-qos-plan/v1", "plan")
  let steps = []
  for i, value in list(field(fields, "steps", "plan"), "plan.steps") {
    steps.push(nonempty(value, "plan.steps[\{i}]"))
  }
  let required = []
  let seen : Map[(String, String), Bool] = Map([])
  match fields.get("required") {
    None => ()
    Some(values) =>
      for i, value in list(values, "plan.required") {
        let path = "plan.required[\{i}]"
        let req = object(value, path)
        let unit = required_text(req, "unit", path)
        let endpoint = required_text(req, "endpoint", path)
        let key = (unit, endpoint)
        if seen.contains(key) {
          fail(path, "duplicate required subscription")
        }
        seen[key] = true
        required.push({
          unit,
          endpoint,
          publisher_unit: optional_text(req, "publisher_unit", path),
        })
      }
  }
  if steps.length() > 128 || required.length() > 512 {
    fail("plan", "plan exceeds 128 steps or 512 requirements")
  }
  { steps, required, }
}

///|
fn has_subscription(snapshot : Snapshot, unit : String, id : String) -> Bool {
  match snapshot.units.get(unit) {
    None => false
    Some(endpoints) => endpoints.any(fn(e) { e.id == id && !e.publisher })
  }
}

///|
fn validate(
  old : Snapshot,
  new : Snapshot,
  plan : Plan,
) -> Unit raise InputError {
  if old.environment != new.environment {
    fail(
      "snapshots.environment", "distro, RMW, domain_id and config_id must match",
    )
  }
  let seen : Map[String, Bool] = Map([])
  for step in plan.steps {
    if seen.contains(step) {
      fail("plan.steps", "duplicate unit " + step)
    }
    if !old.units.contains(step) || !new.units.contains(step) {
      fail(
        "plan.steps",
        "unit absent from a snapshot: " +
        step +
        " (use an empty endpoint list for additions/removals)",
      )
    }
    seen[step] = true
  }
  if seen.length() != old.units.length() || seen.length() != new.units.length() {
    fail(
      "plan.steps", "order must include every unit exactly once, with matching snapshot unit IDs",
    )
  }
  for req in plan.required {
    if !has_subscription(old, req.unit, req.endpoint) &&
      !has_subscription(new, req.unit, req.endpoint) {
      fail(
        "plan.required",
        "subscription absent from both snapshots: " +
        req.unit +
        "/" +
        req.endpoint,
      )
    }
    match req.publisher_unit {
      Some(id) if !seen.contains(id) =>
        fail("plan.required", "unknown publisher_unit " + id)
      _ => ()
    }
  }
}
