///|
fn[T : ToJson] nullable(value : T?) -> Json {
  value.map(fn(x) { @json.to_json(x) }).unwrap_or(@json.null)
}

///|
priv struct ActiveEndpoint {
  unit : String
  generation : String
  source : String
  endpoint : Endpoint
}

///|
priv struct Issue {
  severity : String
  code : String
  subscription : ActiveEndpoint?
  publisher : ActiveEndpoint?
  policy : String?
  offered : String?
  requested : String?
  detail : String
  requirement : Requirement?
}

///|
fn issue(
  severity : String,
  code : String,
  detail : String,
  subscription? : ActiveEndpoint,
  publisher? : ActiveEndpoint,
  policy? : String,
  offered? : String,
  requested? : String,
  requirement? : Requirement,
) -> Issue {
  {
    severity,
    code,
    detail,
    subscription,
    publisher,
    policy,
    offered,
    requested,
    requirement,
  }
}

///|
fn policy_issue(
  output : Array[Issue],
  publisher : ActiveEndpoint,
  subscription : ActiveEndpoint,
  policy : String,
  offered : String?,
  requested : String?,
  weak : String,
  strong : String,
) -> Unit {
  let common = match (offered, requested) {
    (Some(o), Some(r)) if (o == weak || o == strong) &&
      (r == weak || r == strong) => true
    _ => false
  }
  if !common {
    output.push(
      issue(
        "unknown",
        "qos_unresolved",
        "Need explicit observed values on both endpoints.",
        subscription~,
        publisher~,
        policy~,
        offered?,
        requested?,
      ),
    )
  } else if offered == Some(weak) && requested == Some(strong) {
    output.push(
      issue(
        "failure",
        "qos_incompatible",
        "Publisher offer is weaker than the subscription request.",
        subscription~,
        publisher~,
        policy~,
        offered?,
        requested?,
      ),
    )
  }
}

///|
fn known_hash(value : String?) -> String? {
  guard value is Some(hash) && hash.length() == 71 && hash.has_prefix("RIHS01_") else {
    return None
  }
  let mut nonzero = false
  for c in hash[7:] {
    if !(('0' <= c && c <= '9') || ('a' <= c && c <= 'f')) {
      return None
    }
    nonzero = nonzero || c != '0'
  }
  if nonzero {
    Some(hash)
  } else {
    None
  }
}

///|
fn environment_json(value : Environment) -> Json {
  Json::object({
    "distro": @json.to_json(value.distro),
    "rmw": @json.to_json(value.rmw),
    "domain_id": @json.to_json(value.domain_id),
    "config_id": @json.to_json(value.config_id),
  })
}

///|
fn pair_issues(
  publisher : ActiveEndpoint,
  subscription : ActiveEndpoint,
) -> Array[Issue] {
  let pub_ep = publisher.endpoint
  let sub_ep = subscription.endpoint
  if pub_ep.message_type != sub_ep.message_type {
    return [
      issue(
        "note",
        "type_mismatch",
        "The topic names match but ROS message types differ.",
        subscription~,
        publisher~,
      ),
    ]
  }
  let output = []
  match (known_hash(pub_ep.type_hash), known_hash(sub_ep.type_hash)) {
    (Some(a), Some(b)) if a != b =>
      return [
        issue(
          "note",
          "type_mismatch",
          "The ROS message type hashes differ.",
          subscription~,
          publisher~,
        ),
      ]
    (Some(_), Some(_)) => ()
    _ =>
      output.push(
        issue(
          "unknown",
          "type_hash_unresolved",
          "At least one endpoint lacks an observed type hash.",
          subscription~,
          publisher~,
        ),
      )
  }
  policy_issue(
    output,
    publisher,
    subscription,
    "reliability",
    pub_ep.reliability,
    sub_ep.reliability,
    "BEST_EFFORT",
    "RELIABLE",
  )
  policy_issue(
    output,
    publisher,
    subscription,
    "durability",
    pub_ep.durability,
    sub_ep.durability,
    "VOLATILE",
    "TRANSIENT_LOCAL",
  )
  if pub_ep.deadline_ns is Some(offered) &&
    sub_ep.deadline_ns is Some(requested) {
    let missing = offered == "unknown" || requested == "unknown"
    // Validated decimal strings avoid floating point rounding on the JS target.
    if missing ||
      (
        requested != "default" &&
        (
          offered == "default" ||
          offered.length() > requested.length() ||
          (offered.length() == requested.length() && offered > requested)
        )
      ) {
      output.push(
        issue(
          if missing {
            "unknown"
          } else {
            "failure"
          },
          if missing {
            "qos_unresolved"
          } else {
            "qos_incompatible"
          },
          if missing {
            "Missing deadline evidence."
          } else {
            "Offered deadline exceeds the requested duration."
          },
          subscription~,
          publisher~,
          policy="deadline_ns",
          offered~,
          requested~,
        ),
      )
    }
  }
  output
}

///|
fn pair_status(issues : Array[Issue]) -> String {
  if issues.any(fn(i) { i.severity == "failure" || i.code == "type_mismatch" }) {
    "unavailable"
  } else if issues.any(fn(i) { i.severity == "unknown" }) {
    "unresolved"
  } else {
    "matched"
  }
}

///|
priv struct Step {
  index : Int32
  action : Action?
  units : Array[(String, String)]
  checked_pairs : Int32
  complete : Bool
  issues : Array[Issue]
  requirements : Array[Json]
}

///|
fn required_route(
  req : Requirement,
  subscriptions : Map[(String, String), ActiveEndpoint],
  routes : Map[(String, String), Array[(String, String, String?)]],
  complete : Bool,
  issues : Array[Issue],
  details : Bool,
) -> Json {
  let sub = subscriptions.get((req.unit, req.endpoint))
  let observed : Map[String, String] = Map([])
  let mut unique = true
  let mut matched = 0
  let mut unresolved = 0
  let unavailable_units : Map[String, Bool] = Map([])
  let mut unavailable = 0
  let confirmed_units : Map[String, Bool] = Map([])
  let unresolved_units : Map[String, Bool] = Map([])
  for route in routes.get((req.unit, req.endpoint)).unwrap_or([]) {
    let (unit, status, identity) = route
    if req.publisher_unit is Some(expected) && unit != expected {
      continue
    }
    match status {
      "matched" => {
        matched += 1
        if identity is Some(gid) {
          if observed.get(gid) is Some(other) && other != unit {
            unique = false
          }
          observed[gid] = unit
        }
        confirmed_units[unit] = confirmed_units.get(unit).unwrap_or(false) ||
          identity is Some(_)
      }
      "unresolved" => {
        unresolved += 1
        unresolved_units[unit] = true
      }
      _ => {
        unavailable += 1
        unavailable_units[unit] = true
      }
    }
  }
  let confirmed = []
  for unit, has_gid in confirmed_units {
    unique = unique && has_gid
    confirmed.push(unit)
  }
  confirmed.sort()
  let uncertain = []
  for unit, _ in unresolved_units {
    if !confirmed_units.contains(unit) {
      uncertain.push(unit)
    }
  }
  uncertain.sort()
  let incompatible = []
  for unit, _ in unavailable_units {
    if !confirmed_units.contains(unit) && !unresolved_units.contains(unit) {
      incompatible.push(unit)
    }
  }
  incompatible.sort()
  let minimum = req.min_publisher_units
  let status = if confirmed.length() >= minimum {
    "matched"
  } else if !complete || confirmed.length() + uncertain.length() >= minimum {
    issues.push(
      issue(
        "unknown",
        "required_unresolved",
        "Confirmed publishing units do not meet the minimum; unresolved evidence could change the result.",
        subscription?=sub,
        requirement=req,
      ),
    )
    "unresolved"
  } else {
    let detail = if sub is None {
      "The required subscription is absent."
    } else if minimum == 1 {
      "The required subscription has no matching publisher in scope."
    } else {
      "The required subscription has \{confirmed.length()} confirmed publishing units; the maximum possible from this snapshot is \{confirmed.length() + uncertain.length()}, below the required \{minimum}."
    }
    issues.push(
      issue(
        "failure",
        "required_unavailable",
        detail,
        subscription?=sub,
        requirement=req,
      ),
    )
    "unavailable"
  }
  if !details {
    return @json.null
  }
  Json::object({
    "unit": @json.to_json(req.unit),
    "endpoint": @json.to_json(req.endpoint),
    "publisher_unit": nullable(req.publisher_unit),
    "status": @json.to_json(status),
    "identity_evidence": @json.to_json(
      if matched == 0 {
        "none"
      } else if unique {
        "distinct_gids"
      } else {
        "logical_units"
      },
    ),
    "matched_publishers": @json.to_json(matched),
    "unresolved_publishers": @json.to_json(unresolved),
    "unavailable_publishers": @json.to_json(unavailable),
    "min_publisher_units": @json.to_json(minimum),
    "confirmed_publisher_units": @json.to_json(confirmed),
    "unavailable_publisher_units": @json.to_json(incompatible),
    "unresolved_publisher_units": @json.to_json(uncertain),
  })
}

///|
priv suberror PairLimit {
  PairLimit
}

///|
fn assess_step(
  old : Snapshot,
  new : Snapshot,
  units : Array[String],
  state : Array[Generation],
  required : Array[Requirement],
  required_only : Bool,
  index : Int32,
  action : Action?,
  pair_budget : Int32,
  details~ : Bool = true,
) -> Step raise PairLimit {
  let publishers : Map[String, Array[ActiveEndpoint]] = Map([])
  let subscriptions : Map[(String, String), ActiveEndpoint] = Map([])
  let ordered_subscriptions = []
  let versions = []
  let issues = []
  let requirements = []
  let mut complete = true
  for i, unit in units {
    let generation = state[i].label()
    if details {
      versions.push((unit, generation))
    }
    let snapshot = match state[i] {
      Old => old
      New => new
      Offline => continue
    }
    complete = complete && snapshot.complete
    for endpoint in snapshot.units[unit] {
      let active = { unit, generation, source: snapshot.source, endpoint, }
      if endpoint.publisher {
        let bucket = match publishers.get(endpoint.topic) {
          Some(existing) => existing
          None => {
            let fresh = []
            publishers[endpoint.topic] = fresh
            fresh
          }
        }
        bucket.push(active)
      } else {
        subscriptions[(unit, endpoint.id)] = active
        ordered_subscriptions.push(active)
      }
    }
  }
  if !complete {
    issues.push(
      issue(
        "unknown", "snapshot_incomplete", "An active snapshot declares incomplete discovery coverage.",
      ),
    )
  }
  let routes : Map[(String, String), Array[(String, String, String?)]] = Map([])
  let mut checked_pairs = 0
  for subscriber in ordered_subscriptions {
    let evaluated = []
    for publisher in publishers.get(subscriber.endpoint.topic).unwrap_or([]) {
      if checked_pairs >= pair_budget {
        raise PairLimit
      }
      checked_pairs += 1
      let findings = pair_issues(publisher, subscriber)
      for finding in findings {
        // Classify routes from the original findings. Only the decision changes.
        if required_only && finding.severity == "failure" {
          issues.push({ ..finding, severity: "advisory", })
        } else {
          issues.push(finding)
        }
      }
      evaluated.push(
        (
          publisher.unit,
          pair_status(findings),
          if details {
            writer_gid(publisher.endpoint.gid)
          } else {
            None
          },
        ),
      )
    }
    routes[(subscriber.unit, subscriber.endpoint.id)] = evaluated
  }
  for req in required {
    requirements.push(
      required_route(req, subscriptions, routes, complete, issues, details),
    )
  }
  {
    index,
    action,
    units: versions,
    checked_pairs,
    complete,
    issues,
    requirements,
  }
}

///|
fn endpoint_json(value : ActiveEndpoint) -> Json {
  let ep = value.endpoint
  Json::object({
    "unit": @json.to_json(value.unit),
    "version": @json.to_json(value.generation),
    "source": @json.to_json(value.source),
    "endpoint": @json.to_json(ep.id),
    "node": @json.to_json(ep.node),
    "topic": @json.to_json(ep.topic),
    "message_type": @json.to_json(ep.message_type),
    "type_hash": nullable(ep.type_hash),
    "gid": nullable(ep.gid),
  })
}

///|
fn requirement_json(value : Requirement) -> Json {
  let fields = {
    "unit": @json.to_json(value.unit),
    "endpoint": @json.to_json(value.endpoint),
    "publisher_unit": nullable(value.publisher_unit),
  }
  if value.min_publisher_units != 1 {
    fields["min_publisher_units"] = @json.to_json(value.min_publisher_units)
  }
  Json::object(fields)
}

///|
fn issue_json(finding : Issue) -> Json {
  Json::object({
    "severity": @json.to_json(finding.severity),
    "code": @json.to_json(finding.code),
    "topic": nullable(finding.subscription.map(fn(s) { s.endpoint.topic })),
    "subscription": finding.subscription
    .map(endpoint_json)
    .unwrap_or(@json.null),
    "publisher": finding.publisher.map(endpoint_json).unwrap_or(@json.null),
    "policy": nullable(finding.policy),
    "offered": nullable(finding.offered),
    "requested": nullable(finding.requested),
    "requirement": finding.requirement
    .map(requirement_json)
    .unwrap_or(@json.null),
    "detail": @json.to_json(finding.detail),
  })
}

///|
fn step_json(step : Step, previous : Array[Issue]?) -> Json {
  let versions = Map([])
  for pair in step.units {
    let (unit, version) = pair
    versions[unit] = @json.to_json(version)
  }
  Json::object({
    "index": @json.to_json(step.index),
    "upgraded_unit": nullable(step.action.bind(Action::upgraded)),
    "action": step.action.map(Action::view).unwrap_or(@json.null),
    "status": @json.to_json(step_status(step)),
    "introduced": previous
    .map(fn(before) { issue_delta(step.issues, before) })
    .unwrap_or(Json::array([])),
    "resolved": previous
    .map(fn(before) { issue_delta(before, step.issues) })
    .unwrap_or(Json::array([])),
    "active_versions": Json::object(versions),
    "checked_pairs": @json.to_json(step.checked_pairs),
    "complete": @json.to_json(step.complete),
    "issues": Json::array(step.issues.map(issue_json)),
    "required": Json::array(step.requirements),
  })
}

///|
fn finding_key(finding : Issue) -> String {
  fn identity(endpoint : ActiveEndpoint?) -> Json {
    match endpoint {
      None => @json.null
      Some(e) =>
        Json::array([
          @json.to_json(e.unit),
          @json.to_json(e.endpoint.id),
          @json.to_json(e.endpoint.topic),
        ])
    }
  }
  let identifiers = if finding.requirement is Some(req) {
    [@json.to_json(finding.code), requirement_json(req)]
  } else {
    [
      @json.to_json(finding.code),
      nullable(finding.policy),
      identity(finding.publisher),
      identity(finding.subscription),
    ]
  }
  Json::array(identifiers).stringify()
}

///|
fn step_status(step : Step) -> String {
  if step.issues.any(fn(finding) { finding.severity == "failure" }) {
    "fail"
  } else if step.issues.any(fn(finding) { finding.severity == "unknown" }) {
    "unknown"
  } else {
    "pass"
  }
}

///|
fn first_issue(step : Step, severity : String) -> Issue? {
  for item in step.issues {
    if item.severity == severity {
      return Some(item)
    }
  }
  None
}

///|
fn issue_delta(current : Array[Issue], other : Array[Issue]) -> Json {
  let keys : Map[String, Bool] = Map([])
  for item in other {
    keys[finding_key(item)] = true
  }
  Json::array(
    current.filter_map(fn(item) {
      if keys.contains(finding_key(item)) {
        None
      } else {
        Some(issue_json(item))
      }
    }),
  )
}

///|
pub struct Report {
  code : Int32
  data : Json
  summary : String
}

///|
priv struct Replay {
  report : Report
  steps : Array[Step]
  first_failure : Int32?
  first_new_failure : Int32?
  first_unknown : Int32?
}

///|
fn verdict(code : Int32) -> String {
  match code {
    0 => "pass"
    1 => "fail"
    _ => "unknown"
  }
}

///|
fn explain(finding : Issue) -> String {
  let sub = finding.subscription
    .map(fn(s) { s.unit + "/" + s.endpoint.id + "@" + s.generation })
    .unwrap_or("")
  let pub_name = finding.publisher
    .map(fn(p) { p.unit + "/" + p.endpoint.id + "@" + p.generation })
    .unwrap_or("")
  let topic = finding.subscription.map(fn(s) { s.endpoint.topic }).unwrap_or("")
  if finding.policy is Some(policy) {
    let offered = finding.offered.unwrap_or("missing")
    let requested = finding.requested.unwrap_or("missing")
    "\{finding.code} \{topic} \{pub_name} -> \{sub}: \{policy} \{offered} -> \{requested}"
  } else if finding.requirement is Some(req) {
    "\{finding.code} \{req.unit}/\{req.endpoint} \{topic}: \{finding.detail}"
  } else if topic != "" {
    "\{finding.code} \{topic} \{pub_name} -> \{sub}: \{finding.detail}"
  } else {
    "\{finding.code}: \{finding.detail}"
  }
}

///|
pub fn analyze(
  old_text : String,
  new_text : String,
  plan_text : String,
) -> Report raise InputError {
  let old = parse_snapshot(old_text, "old")
  let new = parse_snapshot(new_text, "new")
  let plan = parse_plan(plan_text)
  let deployment = prepare(old, new, plan)
  replay(old, new, plan, deployment).report
}

///|
fn replay(
  old : Snapshot,
  new : Snapshot,
  plan : Plan,
  deployment : Deployment,
) -> Replay raise InputError {
  let steps = []
  let step_views = []
  let mut previous : Array[Issue]? = None
  let baseline : Map[String, Bool] = Map([])
  let mut first_failure : Int32? = None
  let mut first_new_failure : Int32? = None
  let mut first_unknown : Int32? = None
  let mut first_qos_mismatch : Int32? = None
  let mut first_required_loss : Int32? = None
  let mut remaining_pairs = 50000
  let body = StringBuilder()
  for index, state in deployment.states {
    let action = if index == 0 { None } else { Some(plan.actions[index - 1]) }
    let step = assess_step(
      old,
      new,
      deployment.units,
      state,
      plan.required,
      plan.required_only,
      index,
      action,
      remaining_pairs,
    ) catch {
      PairLimit =>
        fail(
          "plan", "pair analysis exceeds the 50000-pair report budget; split the scenario",
        )
    }
    remaining_pairs -= step.checked_pairs
    steps.push(step_json(step, previous))
    step_views.push(step)
    previous = Some(step.issues)
    let label = action
      .map(fn(a) { a.kind.label() + " " + a.unit })
      .unwrap_or("all old")
    let mut failures = 0
    let mut unknowns = 0
    for finding in step.issues {
      if finding.code == "qos_incompatible" && first_qos_mismatch is None {
        first_qos_mismatch = Some(index)
      }
      if finding.severity == "failure" {
        failures += 1
        if first_failure is None {
          first_failure = Some(index)
        }
        if finding.code == "required_unavailable" && first_required_loss is None {
          first_required_loss = Some(index)
        }
        let key = finding_key(finding)
        if index == 0 {
          baseline[key] = true
        } else if first_new_failure is None && !baseline.contains(key) {
          first_new_failure = Some(index)
        }
      } else if finding.severity == "unknown" {
        unknowns += 1
        if first_unknown is None {
          first_unknown = Some(index)
        }
      }
    }
    body.write_string(
      "S\{index}  \{label}  pairs=\{step.checked_pairs}  failures=\{failures}  unknown=\{unknowns}\n",
    )
    // Keep terminal output readable. JSON contains all findings at each step.
    for i, finding in step.issues {
      if i >= 8 {
        body.write_string("  ... use --json for all findings\n")
        break
      }
      body.write_string("  " + explain(finding) + "\n")
    }
  }
  let (code, status) = if first_failure is Some(_) {
    (1, "fail")
  } else if first_unknown is Some(_) {
    (2, "unknown")
  } else {
    (0, "pass")
  }
  let mut header = "ROS 2 QoS preflight: " +
    status +
    (if old.deadlines {
      " (Jazzy / Fast DDS, reliability + durability + deadline)\n"
    } else {
      " (Jazzy / Fast DDS; reliability + durability)\n"
    })
  if plan.required_only {
    header += "Required subscriptions only. Incompatible links remain visible.\n"
  }
  if first_new_failure is Some(index) {
    header += "First new failure: S\{index}\n"
  }
  if first_failure == Some(0) {
    header += "Baseline S0 already has a failure.\n"
  }
  if first_unknown is Some(index) {
    header += "First unresolved evidence: S\{index}\n"
  }
  let report : Report = {
    code,
    summary: header + body.to_string(),
    data: Json::object({
      "schema": @json.to_json("ros2-qos-report/v1"),
      "tool_version": @json.to_json(version),
      "status": @json.to_json(status),
      "exit_code": @json.to_json(code),
      "scope": @json.to_json(
        if old.deadlines {
          "stable states, Jazzy/Fast DDS, reliability, durability and deadline"
        } else {
          "stable states; same Jazzy/Fast DDS environment; reliability and durability only"
        },
      ),
      "environment": environment_json(old.environment),
      "objective": @json.to_json(
        if plan.required_only {
          "required"
        } else {
          "strict"
        },
      ),
      "old_source": @json.to_json(old.source),
      "new_source": @json.to_json(new.source),
      "first_failure": nullable(first_failure),
      "first_new_failure": nullable(first_new_failure),
      "first_qos_mismatch": nullable(first_qos_mismatch),
      "first_required_loss": nullable(first_required_loss),
      "first_unknown": nullable(first_unknown),
      "steps": Json::array(steps),
    }),
  }
  {
    report,
    steps: step_views,
    first_failure,
    first_new_failure,
    first_unknown,
  }
}
