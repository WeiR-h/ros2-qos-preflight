///|
priv struct Difference {
  severity : String
  code : String
  unit : String?
  endpoint : String?
  field : String?
  expected : Json
  observed : Json
}

///|
fn difference(
  severity : String,
  code : String,
  expected : Json,
  observed : Json,
  unit? : String,
  endpoint? : String,
  field? : String,
) -> Difference {
  { severity, code, unit, endpoint, field, expected, observed, }
}

///|
fn text_difference(
  output : Array[Difference],
  unit : String,
  endpoint : String,
  field : String,
  expected : String,
  observed : String,
) -> Unit {
  if expected != observed {
    output.push(
      difference(
        "drift",
        "endpoint_changed",
        @json.to_json(expected),
        @json.to_json(observed),
        unit~,
        endpoint~,
        field~,
      ),
    )
  }
}

///|
fn optional_difference(
  output : Array[Difference],
  unit : String,
  endpoint : String,
  field : String,
  expected : String?,
  observed : String?,
  resolved : Bool,
) -> Unit {
  if !resolved {
    output.push(
      difference(
        "unknown",
        "field_unresolved",
        nullable(expected),
        nullable(observed),
        unit~,
        endpoint~,
        field~,
      ),
    )
  } else if expected != observed {
    output.push(
      difference(
        "drift",
        "endpoint_changed",
        nullable(expected),
        nullable(observed),
        unit~,
        endpoint~,
        field~,
      ),
    )
  }
}

///|
fn explicit_policy(value : String?, weak : String, strong : String) -> Bool {
  value == Some(weak) || value == Some(strong)
}

///|
fn compare_endpoint(
  output : Array[Difference],
  unit : String,
  a : Endpoint,
  b : Endpoint,
) -> Unit {
  let endpoint = a.id
  if a.deadline_ns is Some(_) {
    optional_difference(
      output,
      unit,
      endpoint,
      "deadline_ns",
      a.deadline_ns,
      b.deadline_ns,
      a.deadline_ns != Some("unknown") && b.deadline_ns != Some("unknown"),
    )
  }
  text_difference(output, unit, endpoint, "node", a.node, b.node)
  text_difference(output, unit, endpoint, "topic", a.topic, b.topic)
  text_difference(
    output,
    unit,
    endpoint,
    "message_type",
    a.message_type,
    b.message_type,
  )
  if a.publisher != b.publisher {
    text_difference(
      output,
      unit,
      endpoint,
      "direction",
      if a.publisher {
        "publisher"
      } else {
        "subscription"
      },
      if b.publisher {
        "publisher"
      } else {
        "subscription"
      },
    )
  }
  optional_difference(
    output,
    unit,
    endpoint,
    "type_hash",
    a.type_hash,
    b.type_hash,
    known_hash(a.type_hash) is Some(_) && known_hash(b.type_hash) is Some(_),
  )
  optional_difference(
    output,
    unit,
    endpoint,
    "reliability",
    a.reliability,
    b.reliability,
    explicit_policy(a.reliability, "BEST_EFFORT", "RELIABLE") &&
    explicit_policy(b.reliability, "BEST_EFFORT", "RELIABLE"),
  )
  optional_difference(
    output,
    unit,
    endpoint,
    "durability",
    a.durability,
    b.durability,
    explicit_policy(a.durability, "VOLATILE", "TRANSIENT_LOCAL") &&
    explicit_policy(b.durability, "VOLATILE", "TRANSIENT_LOCAL"),
  )
}

///|
fn compare_unit(
  output : Array[Difference],
  unit : String,
  expected : Array[Endpoint],
  observed : Array[Endpoint],
  complete : Bool,
) -> Unit {
  // Both arrays are sorted by stable endpoint ID during decoding.
  let mut i = 0
  let mut j = 0
  let absence_severity = if complete { "drift" } else { "unknown" }
  while i < expected.length() || j < observed.length() {
    if i < expected.length() &&
      j < observed.length() &&
      expected[i].id == observed[j].id {
      compare_endpoint(output, unit, expected[i], observed[j])
      i += 1
      j += 1
    } else if j == observed.length() ||
      (i < expected.length() && expected[i].id < observed[j].id) {
      let entry = expected[i]
      output.push(
        difference(
          absence_severity,
          "endpoint_missing",
          @json.to_json(entry.topic),
          @json.null,
          unit~,
          endpoint=entry.id,
        ),
      )
      i += 1
    } else {
      let entry = observed[j]
      output.push(
        difference(
          absence_severity,
          "endpoint_unexpected",
          @json.null,
          @json.to_json(entry.topic),
          unit~,
          endpoint=entry.id,
        ),
      )
      j += 1
    }
  }
}

///|
fn read_observations(
  text : String,
  stages : Int32,
) -> Array[Snapshot] raise InputError {
  let path = "observed"
  let fields = object(parse_document(text, path), path)
  check_schema(fields, "ros2-qos-observations/v1", path)
  keys_allowed(fields, ["schema", "stages"], path)
  let entries = list(field(fields, "stages", path), "observed.stages")
  if entries.length() != stages {
    fail(
      "observed.stages",
      "expected exactly one snapshot for each of the \{stages} plan states",
    )
  }
  let output = []
  for i, entry in entries {
    let location = "observed.stages[\{i}]"
    let properties = object(entry, location)
    keys_allowed(properties, ["index", "snapshot"], location)
    match field(properties, "index", location) {
      Number(n, ..) if n == i.to_double() => ()
      _ => fail(location + ".index", "must equal the stage index \{i}")
    }
    output.push(
      decode_snapshot(
        field(properties, "snapshot", location),
        location + ".snapshot",
      ),
    )
  }
  output
}

///|
fn snapshot_differences(
  old : Snapshot,
  new : Snapshot,
  observed : Snapshot,
  units : Array[String],
  state : Array[Generation],
  path : String,
) -> Array[Difference] raise InputError {
  if units.length() != observed.units.length() ||
    units.any(fn(id) { !observed.units.contains(id) }) {
    fail(
      path + ".units",
      "observed snapshot must list the same unit IDs, including offline units",
    )
  }
  if observed.deadlines != old.deadlines {
    fail(path + ".schema", "observation must use the same policy schema")
  }
  if observed.environment != old.environment {
    return [
      difference(
        "drift",
        "environment_changed",
        environment_json(old.environment),
        environment_json(observed.environment),
      ),
    ]
  }
  let output = []
  let expected_complete = (old.complete || !state.contains(Old)) &&
    (new.complete || !state.contains(New))
  let complete = expected_complete && observed.complete
  if !complete {
    output.push(
      difference(
        "unknown",
        "snapshot_incomplete",
        @json.to_json(expected_complete),
        @json.to_json(observed.complete),
      ),
    )
  }
  for i, unit in units {
    let expected = match state[i] {
      Old => old.units[unit]
      New => new.units[unit]
      Offline => []
    }
    compare_unit(output, unit, expected, observed.units[unit], complete)
  }
  output
}

///|
fn discrepancy_json(item : Difference) -> Json {
  Json::object({
    "severity": @json.to_json(item.severity),
    "code": @json.to_json(item.code),
    "unit": nullable(item.unit),
    "endpoint": nullable(item.endpoint),
    "field": nullable(item.field),
    "expected": item.expected,
    "observed": item.observed,
  })
}

///|
fn discrepancy_label(item : Difference) -> String {
  let parts = [item.unit, item.endpoint, item.field].filter_map(fn(value) {
    value
  })
  let location = parts.join("/")
  "\{item.code} \{location}: expected \{item.expected.stringify()}, observed \{item.observed.stringify()}"
}

///|
pub fn verify(
  old_text : String,
  new_text : String,
  plan_text : String,
  observed_text : String,
) -> Report raise InputError {
  let old = parse_snapshot(old_text, "old")
  let new = parse_snapshot(new_text, "new")
  let plan = parse_plan(plan_text)
  let deployment = prepare(old, new, plan)
  let observed = read_observations(observed_text, deployment.states.length())
  let stages = []
  let body = StringBuilder()
  let mut first_drift : Int32? = None
  let mut first_unknown : Int32? = None
  let mut discrepancies = 0
  for i, state in deployment.states {
    let captured = observed[i]
    let findings = snapshot_differences(
      old,
      new,
      captured,
      deployment.units,
      state,
      "observed.stages[\{i}].snapshot",
    )
    discrepancies += findings.length()
    if discrepancies > 20000 {
      fail(
        "observed", "verified evidence exceeds the 20000-discrepancy report budget; narrow the scope",
      )
    }
    let drift = findings.any(fn(d) { d.severity == "drift" })
    let unknown = findings.any(fn(d) { d.severity == "unknown" })
    if drift && first_drift is None {
      first_drift = Some(i)
    }
    if unknown && first_unknown is None {
      first_unknown = Some(i)
    }
    let status = if drift {
      "drift"
    } else if unknown {
      "unknown"
    } else {
      "match"
    }
    let action = if i == 0 { @json.null } else { plan.actions[i - 1].view() }
    stages.push(
      Json::object({
        "index": @json.to_json(i),
        "action": action,
        "source": @json.to_json(captured.source),
        "status": @json.to_json(status),
        "differences": Json::array(findings.map(discrepancy_json)),
      }),
    )
    body.write_string("S\{i}  \{status}  source=\{captured.source}\n")
    for j, finding in findings {
      if j >= 5 {
        body.write_string("  ... use --json for all differences\n")
        break
      }
      body.write_string("  " + discrepancy_label(finding) + "\n")
    }
  }
  let (code, status) = if first_drift is Some(_) {
    (1, "drift")
  } else if first_unknown is Some(_) {
    (2, "unknown")
  } else {
    (0, "match")
  }
  {
    code,
    summary: "ROS 2 snapshot verification: \{status} (graph comparison)\n" +
    body.to_string(),
    data: Json::object({
      "schema": @json.to_json("ros2-qos-verification/v1"),
      "tool_version": @json.to_json(version),
      "scope": @json.to_json(
        "compare captured graphs with planned graphs; excludes compatibility and packet delivery verdicts",
      ),
      "status": @json.to_json(status),
      "exit_code": @json.to_json(code),
      "first_drift": nullable(first_drift),
      "first_unknown": nullable(first_unknown),
      "stages": Json::array(stages),
    }),
  }
}

///|
/// Check one captured stage before proceeding with a rollout.
pub fn gate(
  old_text : String,
  new_text : String,
  plan_text : String,
  observed_text : String,
  stage : Int32,
) -> Report raise InputError {
  let old = parse_snapshot(old_text, "old")
  let new = parse_snapshot(new_text, "new")
  let plan = parse_plan(plan_text)
  let deployment = prepare(old, new, plan)
  guard stage >= 0 && stage < deployment.states.length() else {
    fail(
      "stage",
      "expected a stage between 0 and \{deployment.states.length() - 1}",
    )
  }
  let captured = parse_snapshot(observed_text, "observed")
  let state = deployment.states[stage]
  let differences = snapshot_differences(
    old,
    new,
    captured,
    deployment.units,
    state,
    "observed",
  )
  let graph_code = if differences.any(fn(d) { d.severity == "drift" }) {
    1
  } else if !differences.is_empty() {
    2
  } else {
    0
  }
  let graph_status = match graph_code {
    0 => "match"
    1 => "drift"
    _ => "unknown"
  }
  let action = if stage == 0 { None } else { Some(plan.actions[stage - 1]) }
  let planned = assess_step(
    old,
    new,
    deployment.units,
    state,
    plan.required,
    plan.required_only,
    stage,
    action,
    50000,
  ) catch {
    PairLimit =>
      fail(
        "plan", "stage exceeds the 50000-pair analysis budget; narrow the scope",
      )
  }
  let qos = step_status(planned)
  let code = if graph_code == 1 || qos == "fail" {
    1
  } else if graph_code == 2 || qos == "unknown" {
    2
  } else {
    0
  }
  let body = StringBuilder()
  body.write_string(
    "ROS 2 rollout gate S\{stage}: \{verdict(code)} (graph=\{graph_status}, planned QoS=\{qos})\n",
  )
  for i, finding in differences {
    if i >= 5 {
      body.write_string("  ... use --json for all differences\n")
      break
    }
    body.write_string("  " + discrepancy_label(finding) + "\n")
  }
  let first = first_issue(
    planned,
    if qos == "fail" {
      "failure"
    } else {
      "unknown"
    },
  )
  match first {
    Some(issue) => body.write_string("  " + explain(issue) + "\n")
    None => ()
  }
  {
    code,
    summary: body.to_string(),
    data: Json::object({
      "schema": @json.to_json("ros2-qos-gate/v1"),
      "tool_version": @json.to_json(version),
      "scope": @json.to_json(
        "one captured stable state, observed graph and all declared policies",
      ),
      "status": @json.to_json(verdict(code)),
      "exit_code": @json.to_json(code),
      "stage": @json.to_json(stage),
      "graph_status": @json.to_json(graph_status),
      "observed_source": @json.to_json(captured.source),
      "graph_differences": Json::array(differences.map(discrepancy_json)),
      "planned": step_json(planned, None),
    }),
  }
}
