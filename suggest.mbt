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
  actions : Array[Action]
  positions : Array[Int32]
  stride : Array[Int32]
  radix : Array[Int32]
  prerequisites : Array[Array[Int32]]
  required : Array[Requirement]
  required_only : Bool
  // The QoS result depends on the generation of each unit, independent of path.
  cache : Array[StateResult?]
  rejections : Array[Json]
  witnessed : Map[Int32, Bool]
  mut remaining_pairs : Int32
  mut evaluated : Int32
  mut failed : Int32
  mut unresolved : Int32
}

///|
// Mixed-radix digits enumerate only the legal lifecycle of each unit.
// A direct replacement has two states, a restart has three.
fn Search::generation(self : Search, key : Int32, i : Int32) -> Generation {
  let digit = key / self.stride[i] % self.radix[i]
  if digit == 0 {
    Old
  } else if digit == self.radix[i] - 1 {
    New
  } else {
    Offline
  }
}

///|
fn Search::inspect(
  self : Search,
  state_key : Int32,
) -> StateResult raise PairLimit {
  if self.cache[state_key] is Some(value) {
    return value
  }
  let state = self.units.mapi(fn(i, _) { self.generation(state_key, i) })
  let step = assess_step(
    self.old,
    self.new,
    self.units,
    state,
    self.required,
    self.required_only,
    0,
    None,
    self.remaining_pairs,
    details=false,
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
  self.cache[state_key] = Some(result)
  result
}

///|
fn Search::reject(
  self : Search,
  parent : Int32,
  next : Int32,
  action : Action?,
  result : StateResult,
) -> Unit {
  if self.rejections.length() >= 8 || self.witnessed.contains(next) {
    return
  }
  let prior = []
  let offline = []
  for i, id in self.units {
    match self.generation(parent, i) {
      New => prior.push(id)
      Offline => offline.push(id)
      Old => ()
    }
  }
  self.witnessed[next] = true
  self.rejections.push(
    Json::object({
      "already_new": @json.to_json(prior),
      "offline": @json.to_json(offline),
      "attempted_unit": nullable(action.map(fn(a) { a.unit })),
      "attempted_action": action.map(Action::view).unwrap_or(@json.null),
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
  actions : Array[Action],
  parent : Array[Int32],
  action_taken : Array[Int32],
  target : Int32,
) -> Array[Action] {
  let reverse = []
  let mut cursor = target
  while cursor != 0 {
    reverse.push(actions[action_taken[cursor]])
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
) -> Array[Action]? raise PairLimit {
  let baseline = self.inspect(0)
  if !accepted(baseline, include_unknown) {
    self.reject(0, 0, None, baseline)
    return None
  }
  let target = self.cache.length() - 1
  let parent = Array::make(self.cache.length(), -1)
  let action_taken = Array::make(self.cache.length(), -1)
  parent[0] = 0
  // Every edge increments exactly one lifecycle digit. The graph is acyclic,
  // and every complete path uses the same number of actions. Explore in plan
  // order, fully exhausting a prefix before trying another path to its state.
  // At most two actions per unit, so stack depth is bounded by 20.
  fn visit(state_key : Int32) -> Bool raise PairLimit {
    for action_index, action in self.actions {
      let position = self.positions[action_index]
      let before = match action.kind {
        Stop | Replace => Old
        Start => Offline
      }
      if self.generation(state_key, position) != before ||
        self.prerequisites[position].any(fn(i) {
          self.generation(state_key, i) != New
        }) {
        continue
      }
      let next = state_key + self.stride[position]
      if parent[next] != -1 {
        continue
      }
      let result = self.inspect(next)
      if !accepted(result, include_unknown) {
        self.reject(state_key, next, Some(action), result)
        continue
      }
      parent[next] = state_key
      action_taken[next] = action_index
      if next == target || visit(next) {
        return true
      }
    }
    false
  }
  if visit(0) {
    Some(build_route(self.actions, parent, action_taken, target))
  } else {
    None
  }
}

///|
priv struct Totals {
  mut blocked_group : Json
  mut evaluated : Int32
  mut failed : Int32
  mut unresolved : Int32
  mut remaining_pairs : Int32
  mut possible : Int32
  mut skipped : Int32
  mut replay_pairs : Int32
  sizes : Array[Int32]
  rejections : Array[Json]
}

///|
/// Scope a search to one connected component. Both versions participate in
/// connectivity because either generation can be active in an intermediate state.
fn components(
  old : Snapshot,
  new : Snapshot,
  plan : Plan,
  units : Array[String],
) -> Array[Array[String]] {
  // Coverage is a global property when any generation is incomplete.
  if !old.complete || !new.complete {
    return [units]
  }
  let labels = Map([])
  for i, id in units {
    labels[id] = i
  }
  fn join(a : String, b : String) -> Unit {
    let left = labels[a]
    let right = labels[b]
    if left != right {
      for id in units {
        if labels[id] == right {
          labels[id] = left
        }
      }
    }
  }
  let topics : Map[String, String] = Map([])
  for snapshot in [old, new] {
    for unit in units {
      for port in snapshot.units[unit] {
        match topics.get(port.topic) {
          Some(first) => join(first, unit)
          None => topics[port.topic] = unit
        }
      }
    }
  }
  for item in plan.required {
    if item.publisher_unit is Some(unit) {
      join(item.unit, unit)
    }
  }
  for rule in plan.precedence {
    join(rule.before, rule.after)
  }
  let groups : Array[Array[String]] = units.map(fn(_) { [] })
  for unit in units {
    groups[labels[unit]].push(unit)
  }
  groups.filter(fn(g) { !g.is_empty() })
}

///|
fn search_group(
  old : Snapshot,
  new : Snapshot,
  plan : Plan,
  units : Array[String],
  budget : Int32,
) -> Search {
  let initial = plan.actions.map(fn(a) { a.unit })
  let positions : Map[String, Int32] = Map([])
  for i, unit in units {
    positions[unit] = i
  }
  let prerequisites : Array[Array[Int32]] = units.map(fn(_) { [] })
  for rule in plan.precedence {
    prerequisites[positions[rule.after]].push(positions[rule.before])
  }
  let radix = Array::make(units.length(), 2)
  for action in plan.actions {
    if action.kind is Stop {
      radix[positions[action.unit]] = 3
    }
  }
  let stride = []
  let mut count = 1
  for base in radix {
    stride.push(count)
    count *= base
  }
  let search : Search = {
    old,
    new,
    units,
    actions: plan.actions,
    positions: initial.map(fn(id) { positions[id] }),
    radix,
    stride,
    prerequisites,
    required: plan.required,
    required_only: plan.required_only,
    cache: Array::make(count, None),
    rejections: [],
    witnessed: Map([]),
    remaining_pairs: budget,
    evaluated: 0,
    failed: 0,
    unresolved: 0,
  }
  search
}

///|
fn suggestion_report(
  code : Int32,
  reason : String,
  initial : Array[String],
  search : Totals?,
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
        "possible_states": @json.to_json(s.possible),
        "component_sizes": @json.to_json(s.sizes),
        "skipped_independent_units": @json.to_json(s.skipped),
        "replay_pair_checks": @json.to_json(s.replay_pairs),
      })
    })
    .unwrap_or(@json.null)
  let rejections = search.map(fn(s) { s.rejections }).unwrap_or([])
  let message = match reason {
    "candidate_passes" =>
      "The recommended order was replayed with the same scope and checks."
    "no_order_without_known_failure" =>
      "Every action order allowed by the plan constraints encounters a confirmed failure in this scope."
    "unresolved_qos" =>
      "An order avoids known failures, but uncertainty prevents a verified recommendation."
    "replay_budget" => "The merged plan exceeds the full replay budget."
    "unit_limit" =>
      "Each connected group supports up to 10 units. Use check for larger coupled plans."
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
      "blocking_component": search
      .map(fn(s) { s.blocked_group })
      .unwrap_or(@json.null),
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
  if plan.required.is_empty() {
    fail(
      "plan.required", "suggest requires at least one required subscription to preserve",
    )
  }
  let initial = plan.actions.map(fn(action) { action.unit })
  let groups = components(old, new, plan, deployment.units)
  if groups.any(fn(group) { group.length() > search_unit_limit }) {
    return suggestion_report(
      2,
      "unit_limit",
      initial,
      None,
      @json.null,
      @json.null,
    )
  }
  let totals : Totals = {
    blocked_group: @json.null,
    evaluated: 0,
    failed: 0,
    unresolved: 0,
    remaining_pairs: search_pair_limit,
    possible: 0,
    skipped: 0,
    replay_pairs: 0,
    sizes: [],
    rejections: [],
  }
  let order = plan.actions.copy()
  let mut uncertain = false
  for group in groups {
    let required = plan.required.filter(fn(item) { group.contains(item.unit) })
    // A singleton with no local pair, requirement or precedence edge is inert.
    // Keep both stop and start at their original positions.
    if group.length() == 1 &&
      required.is_empty() &&
      [old, new].all(fn(snapshot) {
        let endpoints = snapshot.units[group[0]]
        endpoints.all(fn(p) { p.publisher }) ||
        endpoints.all(fn(p) { !p.publisher })
      }) {
      totals.skipped += 1
      continue
    }
    let slots = []
    let actions = []
    for i, action in plan.actions {
      if group.contains(action.unit) {
        slots.push(i)
        actions.push(action)
      }
    }
    let subplan : Plan = {
      actions,
      required,
      required_only: plan.required_only,
      precedence: plan.precedence.filter(fn(rule) {
        group.contains(rule.before)
      }),
    }
    let search = search_group(old, new, subplan, group, totals.remaining_pairs)
    totals.sizes.push(group.length())
    totals.possible += search.cache.length()
    let mut exhausted = false
    let result = search.find_route(false) catch {
      PairLimit => {
        exhausted = true
        None
      }
    }
    let mut blocked = false
    if !exhausted && result is None && search.unresolved == 0 {
      // The reachable frontier contains no unknown edge to reconsider.
      blocked = true
    } else if !exhausted && result is None {
      // A second pass may admit unknown states but never yields a recommendation.
      let possible = search.find_route(true) catch {
        PairLimit => {
          exhausted = true
          None
        }
      }
      blocked = possible is None
    }
    totals.evaluated += search.evaluated
    totals.failed += search.failed
    totals.unresolved += search.unresolved
    totals.remaining_pairs = if exhausted { 0 } else { search.remaining_pairs }
    for item in search.rejections {
      if totals.rejections.length() < 32 {
        totals.rejections.push(item)
      }
    }
    if exhausted {
      return suggestion_report(
        2,
        "pair_budget",
        initial,
        Some(totals),
        @json.null,
        @json.null,
      )
    }
    if blocked {
      totals.blocked_group = search.blockers()
      return suggestion_report(
        1,
        "no_order_without_known_failure",
        initial,
        Some(totals),
        @json.null,
        @json.null,
      )
    }
    if result is Some(route) {
      for j, action in route {
        order[slots[j]] = action
      }
    } else {
      uncertain = true
    }
  }
  if uncertain {
    return suggestion_report(
      2,
      "unresolved_qos",
      initial,
      Some(totals),
      @json.null,
      @json.null,
    )
  }
  let candidate : Plan = {
    actions: order,
    required: plan.required,
    required_only: plan.required_only,
    precedence: plan.precedence,
  }
  let layout = prepare(old, new, candidate)
  let run = replay(old, new, candidate, layout) catch {
    Invalid(reason) => {
      if reason.contains("50000-pair report budget") {
        return suggestion_report(
          2,
          "replay_budget",
          initial,
          Some(totals),
          @json.null,
          @json.null,
        )
      }
      raise Invalid(reason)
    }
  }
  for step in run.steps {
    totals.replay_pairs += step.checked_pairs
  }
  if run.report.code != 0 {
    fail("suggest", "the candidate did not pass replay")
  }
  let explicit = order.any(fn(a) { a.kind is Stop })
  let fields = {
    "schema": @json.to_json(
      if explicit {
        "ros2-qos-plan/v2"
      } else {
        "ros2-qos-plan/v1"
      },
    ),
    "steps": if explicit {
      Json::array(order.map(Action::view))
    } else {
      @json.to_json(order.map(fn(a) { a.unit }))
    },
    "required": Json::array(plan.required.map(requirement_json)),
  }
  if plan.required_only {
    fields["objective"] = @json.to_json("required")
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
    Some(totals),
    Json::object(fields),
    run.report.data,
  )
}

///|
/// Summarize the complete failed component, independent of the eight examples.
/// Each failed state contributes exactly its first blocking issue.
fn Search::blockers(self : Search) -> Json {
  let counts : Map[String, Int32] = Map([])
  for state in self.cache {
    if state is Some(result) &&
      result.status == "fail" &&
      result.witness is Some(issue) {
      counts[issue.code] = counts.get(issue.code).unwrap_or(0) + 1
    }
  }
  Json::object({
    "units": @json.to_json(self.units),
    "first_failures": @json.to_json(counts),
    "failed_states": @json.to_json(self.failed),
    "unknown_states": @json.to_json(self.unresolved),
    "explored_states": @json.to_json(self.evaluated),
    "scope": Json::string("original_actions_only"),
  })
}
