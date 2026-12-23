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
  deadline_ns : String?
}

///|
priv struct Snapshot {
  deadlines : Bool
  environment : Environment
  source : String
  complete : Bool
  units : Map[String, Array[Endpoint]]
}

///|
#derive(Eq)
priv struct Requirement {
  unit : String
  endpoint : String
  publisher_unit : String?
  min_publisher_units : Int32
}

///|
#derive(Eq)
priv struct Precedence {
  before : String
  after : String
}

///|
priv struct Plan {
  required_only : Bool
  actions : Array[Action]
  required : Array[Requirement]
  precedence : Array[Precedence]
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
fn writer_gid(value : String?) -> String? {
  guard value is Some(s) && s.length() == 32 else { return None }
  let mut nonzero = false
  for c in s {
    if !(('0' <= c && c <= '9') ||
      ('a' <= c && c <= 'f') ||
      ('A' <= c && c <= 'F')) {
      return None
    }
    nonzero = nonzero || c != '0'
  }
  if nonzero {
    Some(s.to_lower())
  } else {
    None
  }
}

///|
fn parse_deadline(
  fields : Map[String, Json],
  enabled : Bool,
  path : String,
) -> String? raise InputError {
  let location = path + ".deadline_ns"
  if !enabled {
    if fields.contains("deadline_ns") {
      fail(location, "requires ros2-qos-snapshot/v2")
    }
    return None
  }
  let value = optional_text(fields, "deadline_ns", path).unwrap_or("unknown")
  if value == "default" || value == "unknown" {
    return Some(value)
  }
  if value.has_prefix("0") ||
    value.length() > 19 ||
    (value.length() == 19 && value > "9223372036854775807") {
    fail(location, "expected a canonical positive int64 nanosecond string")
  }
  for c in value {
    if c < '0' || c > '9' {
      fail(location, "expected decimal digits, default or unknown")
    }
  }
  Some(value)
}

///|
fn parse_endpoint(
  value : Json,
  path : String,
  deadlines : Bool,
) -> Endpoint raise InputError {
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
    deadline_ns: parse_deadline(fields, deadlines, path),
    reliability: optional_text(fields, "reliability", path),
    durability: optional_text(fields, "durability", path),
  }
}

///|
fn parse_snapshot(text : String, path : String) -> Snapshot raise InputError {
  decode_snapshot(parse_document(text, path), path)
}

///|
fn decode_snapshot(value : Json, path : String) -> Snapshot raise InputError {
  let fields = object(value, path)
  let deadlines = match required_text(fields, "schema", path) {
    "ros2-qos-snapshot/v1" => false
    "ros2-qos-snapshot/v2" => true
    _ =>
      fail(
        path + ".schema",
        "expected ros2-qos-snapshot/v1 or ros2-qos-snapshot/v2",
      )
  }
  let complete = match field(fields, "complete", path) {
    True => true
    False => false
    _ => fail(path + ".complete", "expected boolean")
  }
  let raw_units = list(field(fields, "units", path), path + ".units")
  if raw_units.is_empty() || raw_units.length() > 128 {
    fail(path + ".units", "expected 1 to 128 deployment units")
  }
  let writers : Map[String, String] = Map([])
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
      let endpoint = parse_endpoint(value, endpoint_path, deadlines)
      if seen.contains(endpoint.id) {
        fail(endpoint_path + ".id", "duplicate endpoint " + endpoint.id)
      }
      if endpoint.publisher && writer_gid(endpoint.gid) is Some(gid) {
        if writers.get(gid) is Some(first) {
          fail(
            endpoint_path + ".gid",
            "duplicate publisher GID, first declared at " + first,
          )
        }
        writers[gid] = endpoint_path + ".gid"
      }
      seen[endpoint.id] = true
      endpoints.push(endpoint)
    }
    endpoints.sort_by(fn(a, b) { a.id.compare(b.id) })
    units[id] = endpoints
  }
  {
    deadlines,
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
fn keys_allowed(
  fields : Map[String, Json],
  allowed : Array[String],
  path : String,
) -> Unit raise InputError {
  for key, _ in fields {
    if !allowed.contains(key) {
      fail(path + "." + key, "unexpected field")
    }
  }
}

///|
fn parse_plan(text : String, path~ : String = "plan") -> Plan raise InputError {
  let fields = object(parse_document(text, path), path)
  let legacy = match required_text(fields, "schema", path) {
    "ros2-qos-plan/v1" => true
    "ros2-qos-plan/v2" => false
    _ => fail(path + ".schema", "expected ros2-qos-plan/v1 or ros2-qos-plan/v2")
  }
  keys_allowed(
    fields,
    ["schema", "steps", "required", "precedence", "objective"],
    path,
  )
  let actions = []
  let raw = list(field(fields, "steps", path), path + ".steps")
  let max = if legacy { 128 } else { 256 }
  if raw.length() > max {
    fail(path + ".steps", "plan exceeds \{max} steps")
  }
  for i, value in raw {
    let location = "\{path}.steps[\{i}]"
    if legacy {
      actions.push({ kind: Replace, unit: nonempty(value, location), })
    } else {
      let fields = object(value, location)
      keys_allowed(fields, ["kind", "unit"], location)
      let kind = match required_text(fields, "kind", location) {
        "replace" => Replace
        "stop" => Stop
        "start" => Start
        _ => fail(location + ".kind", "expected replace, stop or start")
      }
      actions.push({ kind, unit: required_text(fields, "unit", location), })
    }
  }
  let required = []
  let seen : Map[(String, String), Bool] = Map([])
  match fields.get("required") {
    None => ()
    Some(values) => {
      let raw = list(values, path + ".required")
      if raw.length() > 512 {
        fail(path + ".required", "plan exceeds 512 requirements")
      }
      for i, value in raw {
        let location = "\{path}.required[\{i}]"
        let req = object(value, location)
        keys_allowed(
          req,
          ["unit", "endpoint", "publisher_unit", "min_publisher_units"],
          location,
        )
        let unit = required_text(req, "unit", location)
        let endpoint = required_text(req, "endpoint", location)
        let key = (unit, endpoint)
        if seen.contains(key) {
          fail(location, "duplicate required subscription")
        }
        seen[key] = true
        let publisher_unit = optional_text(req, "publisher_unit", location)
        let min_publisher_units = match req.get("min_publisher_units") {
          None => 1
          Some(Number(n, ..)) if n >= 1.0 &&
            n <= 128.0 &&
            n == n.to_int().to_double() => n.to_int()
          _ =>
            fail(
              location + ".min_publisher_units",
              "expected an integer between 1 and 128",
            )
        }
        if publisher_unit is Some(_) && min_publisher_units > 1 {
          fail(
            location, "a specific publisher_unit permits only one publishing unit",
          )
        }
        required.push({ unit, endpoint, publisher_unit, min_publisher_units, })
      }
    }
  }
  required.sort_by(fn(a, b) {
    if a.unit == b.unit {
      a.endpoint.compare(b.endpoint)
    } else {
      a.unit.compare(b.unit)
    }
  })
  let precedence = match fields.get("precedence") {
    None => []
    Some(value) => parse_precedence(value, path + ".precedence")
  }
  let required_only = match fields.get("objective") {
    None | Some(String("strict")) => false
    Some(String("required")) => {
      if required.is_empty() {
        fail(
          path + ".required",
          "required objective needs at least one subscription",
        )
      }
      true
    }
    _ => fail(path + ".objective", "expected strict or required")
  }
  { actions, required, precedence, required_only, }
}

///|
fn parse_precedence(
  value : Json,
  path : String,
) -> Array[Precedence] raise InputError {
  let entries = list(value, path)
  if entries.length() > 256 {
    fail(path, "plan exceeds 256 precedence constraints")
  }
  let result = []
  let seen : Map[(String, String), Bool] = Map([])
  for i, entry in entries {
    let location = "\{path}[\{i}]"
    let fields = object(entry, location)
    keys_allowed(fields, ["before", "after"], location)
    let before = required_text(fields, "before", location)
    let after = required_text(fields, "after", location)
    if before == after || seen.contains((before, after)) {
      fail(
        location, "precedence may not repeat or refer to the same unit twice",
      )
    }
    seen[(before, after)] = true
    result.push({ before, after, })
  }
  result.sort_by(fn(a, b) {
    if a.before == b.before {
      a.after.compare(b.after)
    } else {
      a.before.compare(b.before)
    }
  })
  result
}

///|
fn has_subscription(snapshot : Snapshot, unit : String, id : String) -> Bool {
  match snapshot.units.get(unit) {
    None => false
    Some(endpoints) => endpoints.any(fn(e) { e.id == id && !e.publisher })
  }
}
