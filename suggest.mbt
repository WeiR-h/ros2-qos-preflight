///|
let search_pair_limit : Int32 = 50000

///|
let search_unit_limit : Int32 = 10

///|
priv struct StateResult {
  status : String
  witness : Issue?
}

///|
priv struct Search {
  old : Snapshot
  new : Snapshot
  units : Array[String]
  order : Array[Int32]
  prerequisites : Array[Int32]
  required : Array[Requirement]
  // The QoS result depends on which units are new, independent of path.
  cache : Array[StateResult?]
  rejections : Array[Json]
  witnessed : Map[Int32, Bool]
  mut remaining_pairs : Int32
  mut evaluated : Int32
  mut failed : Int32
  mut unresolved : Int32
}

///|
fn mask_has(mask : Int32, position : Int32) -> Bool {
  (mask & (1 << position)) != 0
}

///|
fn Search::inspect(self : Search, mask : Int32) -> StateResult raise PairLimit {
  if self.cache[mask] is Some(value) {
    return value
  }
  let state = self.units.mapi(fn(i, _) {
    if mask_has(mask, i) {
      New
    } else {
      Old
    }
  })
  let step = assess_step(
    self.old,
    self.new,
    self.units,
    state,
    self.required,
    0,
    None,
    self.remaining_pairs,
  )
  self.remaining_pairs -= step.checked_pairs
  self.evaluated += 1
  let status = step_status(step)
  let witness = match status {
    "fail" => {
      self.failed += 1
      first_issue(step, "failure")
    }
    "unknown" => {
      self.unresolved += 1
      first_issue(step, "unknown")
    }
    _ => None
  }
  let result = { status, witness, }
  self.cache[mask] = Some(result)
  result
}

///|
fn Search::reject(
  self : Search,
  parent : Int32,
  next : Int32,
  unit : String?,
  result : StateResult,
) -> Unit {
  if self.rejections.length() >= 8 || self.witnessed.contains(next) {
    return
  }
  let prior = []
  for i, id in self.units {
    if mask_has(parent, i) {
      prior.push(id)
    }
  }
  self.witnessed[next] = true
  self.rejections.push(
    Json::object({
      "already_new": @json.to_json(prior),
      "attempted_unit": nullable(unit),
      "status": @json.to_json(result.status),
      "issue": result.witness.map(issue_json).unwrap_or(@json.null),
    }),
  )
}

///|
fn accepted(result : StateResult, include_unknown : Bool) -> Bool {
  result.status == "pass" || (include_unknown && result.status == "unknown")
}

///|
fn build_route(
  units : Array[String],
  parent : Array[Int32],
  replaced : Array[Int32],
  target : Int32,
) -> Array[String] {
  let reverse = []
  let mut cursor = target
  while cursor != 0 {
    reverse.push(units[replaced[cursor]])
    cursor = parent[cursor]
  }
  let order = []
  for i in 0..<reverse.length() {
    order.push(reverse[reverse.length() - 1 - i])
  }
  order
}

///|
fn Search::find_route(
  self : Search,
  include_unknown : Bool,
) -> Array[String]? raise PairLimit {
  let baseline = self.inspect(0)
  if !accepted(baseline, include_unknown) {
    self.reject(0, 0, None, baseline)
    return None
  }
  let target = self.cache.length() - 1
  let queue = [0]
  let parent = Array::make(self.cache.length(), -1)
  let replaced = Array::make(self.cache.length(), -1)
  parent[0] = 0
  let mut cursor = 0
  while cursor < queue.length() {
    let mask = queue[cursor]
    cursor += 1
    for position in self.order {
      let required = self.prerequisites[position]
      if mask_has(mask, position) || (mask & required) != required {
        continue
      }
      let next = mask | (1 << position)
      if parent[next] != -1 {
        continue
      }
      let result = self.inspect(next)
      if !accepted(result, include_unknown) {
        self.reject(mask, next, Some(self.units[position]), result)
        continue
      }
      parent[next] = mask
      replaced[next] = position
      if next == target {
        return Some(build_route(self.units, parent, replaced, target))
      }
      queue.push(next)
    }
  }
  None
}

///|
fn suggestion_report(
  code : Int32,
  reason : String,
  initial : Array[String],
  search : Search?,
  recommendation : Json,
  replayed : Json,
) -> Report {
  let status = match code {
    0 => "suggested"
    1 => "blocked"
    _ => "indeterminate"
  }
  let metrics = search
    .map(fn(s) {
      Json::object({
        "states_evaluated": @json.to_json(s.evaluated),
        "states_with_known_failure": @json.to_json(s.failed),
        "states_with_uncertainty_only": @json.to_json(s.unresolved),
        "pair_checks": @json.to_json(search_pair_limit - s.remaining_pairs),
        "possible_states": @json.to_json(s.cache.length()),
      })
    })
    .unwrap_or(@json.null)
  let rejections = search.map(fn(s) { s.rejections }).unwrap_or([])
  let message = match reason {
    "candidate_passes" =>
      "The recommended order was replayed with the same scope and checks."
    "no_order_without_known_failure" =>
      "Every single-replacement order allowed by the plan constraints encounters a confirmed failure in this scope."
    "unresolved_qos" =>
      "An order avoids known failures, but uncertainty prevents a verified recommendation."
    "unit_limit" =>
      "Search covers up to 10 units. A larger plan can still be replayed with check."
    _ =>
      "Search exhausted its pair-check budget. No feasibility conclusion was reached."
  }
  let order_line = match recommendation {
    Object(fields) => "Recommended steps: " + fields["steps"].stringify() + "\n"
    _ => ""
  }
  {
    code,
    summary: "ROS 2 QoS order search: \{status}\n" + message + "\n" + order_line,
    data: Json::object({
      "schema": @json.to_json("ros2-qos-suggestion/v1"),
      "tool_version": @json.to_json(version),
      "exit_code": @json.to_json(code),
      "status": @json.to_json(status),
      "reason": @json.to_json(reason),
      "initial_order": @json.to_json(initial),
      "recommended_plan": recommendation,
      "replayed": replayed,
      "metrics": metrics,
      "examples_of_rejected_states": Json::array(rejections),
    }),
  }
}

///|
pub fn suggest(
  old_text : String,
  new_text : String,
  plan_text : String,
) -> Report raise InputError {
  let old = parse_snapshot(old_text, "old")
  let new = parse_snapshot(new_text, "new")
  let plan = parse_plan(plan_text)
  let deployment = prepare(old, new, plan)
  if plan.actions.any(fn(a) {
      match a.kind {
        Replace => false
        _ => true
      }
    }) {
    fail(
      "plan", "suggest requires replace-only actions; use check or compare for stop/start",
    )
  }
  if plan.required.is_empty() {
    fail(
      "plan.required", "suggest requires at least one required subscription to preserve",
    )
  }
  let initial = plan.actions.map(fn(action) { action.unit })
  if deployment.units.length() > search_unit_limit {
    return suggestion_report(
      2,
      "unit_limit",
      initial,
      None,
      @json.null,
      @json.null,
    )
  }
  let positions : Map[String, Int32] = Map([])
  for i, unit in deployment.units {
    positions[unit] = i
  }
  let prerequisites = Array::make(deployment.units.length(), 0)
  for rule in plan.precedence {
    let index = positions[rule.after]
    prerequisites[index] = prerequisites[index] | (1 << positions[rule.before])
  }
  let search : Search = {
    old,
    new,
    units: deployment.units,
    order: initial.map(fn(id) { positions[id] }),
    prerequisites,
    required: plan.required,
    cache: Array::make(1 << deployment.units.length(), None),
    rejections: [],
    witnessed: Map([]),
    remaining_pairs: search_pair_limit,
    evaluated: 0,
    failed: 0,
    unresolved: 0,
  }
  let route = search.find_route(false) catch {
    PairLimit => {
      search.remaining_pairs = 0
      return suggestion_report(
        2,
        "pair_budget",
        initial,
        Some(search),
        @json.null,
        @json.null,
      )
    }
  }
  if route is Some(order) {
    let candidate : Plan = {
      actions: order.map(fn(unit) { { kind: Replace, unit, } }),
      required: plan.required,
      precedence: plan.precedence,
    }
    let run = replay(old, new, candidate, prepare(old, new, candidate))
    if run.report.code != 0 {
      fail("suggest", "the candidate did not pass replay")
    }
    let fields = {
      "schema": @json.to_json("ros2-qos-plan/v1"),
      "steps": @json.to_json(order),
      "required": Json::array(plan.required.map(requirement_json)),
    }
    if !plan.precedence.is_empty() {
      fields["precedence"] = Json::array(
        plan.precedence.map(fn(rule) {
          Json::object({
            "before": @json.to_json(rule.before),
            "after": @json.to_json(rule.after),
          })
        }),
      )
    }
    return suggestion_report(
      0,
      "candidate_passes",
      initial,
      Some(search),
      Json::object(fields),
      run.report.data,
    )
  }
  // This second traversal admits unknown states to distinguish uncertainty
  // from a graph with no path even when unknown states are provisionally allowed.
  let possible = search.find_route(true) catch {
    PairLimit => {
      search.remaining_pairs = 0
      return suggestion_report(
        2,
        "pair_budget",
        initial,
        Some(search),
        @json.null,
        @json.null,
      )
    }
  }
  let (code, reason) = if possible is Some(_) {
    (2, "unresolved_qos")
  } else {
    (1, "no_order_without_known_failure")
  }
  suggestion_report(code, reason, initial, Some(search), @json.null, @json.null)
}
