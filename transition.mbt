///|
priv struct Spare {
  unit : String
  origin : String
  writer : Endpoint
}

///|
priv struct Cost {
  extra : Int32
  peak : Int32
  residence : Int32
}

///|
fn Cost::less(self : Cost, other : Cost) -> Bool {
  self.extra < other.extra ||
  (
    self.extra == other.extra &&
    (
      self.peak < other.peak ||
      (self.peak == other.peak && self.residence < other.residence)
    )
  )
}

///|
fn Cost::view(self : Cost) -> Json {
  Json::object({
    "extra": @json.to_json(self.extra),
    "peak": @json.to_json(self.peak),
    "residence": @json.to_json(self.residence),
  })
}

///|
priv struct Move {
  action : Json
  base : Int32
  temporary : Int32
}

///|
priv struct Transition {
  search : Search
  units : Array[String]
  spares : Array[Spare]
  capacity : Int32
  strides : Array[Int32]
  // For a given lifecycle and peak, only the smallest residence can improve the suffix.
  labels : Map[(Int32, Int32, Int32), Int32]
  history : Array[Move]
  mut best : Cost?
  mut route : Array[Move]
  mut visited : Int32
  limit : Int32
  mut partial : Bool
  mut stopped : Bool
}

///|
fn Transition::state(
  self : Transition,
  base : Int32,
  temporary : Int32,
) -> Array[Generation] {
  let state = self.search.units.mapi(fn(i, _) {
    self.search.generation(base, i)
  })
  for stride in self.strides {
    state.push(if temporary / stride % 3 == 1 { Old } else { Offline })
  }
  state
}

///|
fn Transition::inspect(
  self : Transition,
  base : Int32,
  temporary : Int32,
  budget : Int32,
) -> Step raise PairLimit {
  let s = self.search
  assess_step(
    s.old,
    s.new,
    self.units,
    self.state(base, temporary),
    s.required,
    s.required_only,
    0,
    None,
    budget,
    details=false,
  )
}

///|
fn Transition::visit(
  self : Transition,
  base : Int32,
  temporary : Int32,
  active : Int32,
  cost : Cost,
) -> Unit raise PairLimit {
  if self.stopped {
    return
  }
  // Charge both entry and mandatory exit on entry. All three lower bounds are monotone.
  if self.best is Some(best) && !cost.less(best) {
    return
  }
  let key = (base, temporary, cost.peak)
  if self.labels.get(key) is Some(prior) && prior <= cost.residence {
    return
  }
  if self.visited >= self.limit {
    self.stopped = true
    return
  }
  self.labels[key] = cost.residence
  self.visited += 1
  let s = self.search
  let assessment = self.inspect(base, temporary, s.remaining_pairs)
  s.remaining_pairs -= assessment.checked_pairs
  match step_status(assessment) {
    "pass" => ()
    "unknown" => {
      self.partial = true
      return
    }
    _ => return
  }
  if base == s.cache.length() - 1 && active == 0 {
    self.best = Some(cost)
    self.route = self.history.copy()
    return
  }
  // Work in a stable order, preferring releases over new allocations.
  for i, spare in self.spares {
    let stride = self.strides[i]
    if temporary / stride % 3 == 1 {
      let action = Json::object({
        "kind": Json::string("withdraw"),
        "unit": Json::string(spare.unit),
      })
      self.history.push({ action, base, temporary: temporary + stride, })
      self.visit(base, temporary + stride, active - 1, {
        ..cost,
        residence: cost.residence + active - 1,
      })
      ignore(self.history.pop())
    }
  }
  for i, action in s.actions {
    let p = s.positions[i]
    let from = match action.kind {
      Start => Offline
      _ => Old
    }
    if s.generation(base, p) != from ||
      s.prerequisites[p].any(fn(j) { s.generation(base, j) != New }) {
      continue
    }
    let next = base + s.stride[p]
    self.history.push({ action: action.view(), base: next, temporary, })
    self.visit(next, temporary, active, {
      ..cost,
      residence: cost.residence + active,
    })
    ignore(self.history.pop())
  }
  if active >= self.capacity || base == s.cache.length() - 1 {
    return
  }
  for i, spare in self.spares {
    let stride = self.strides[i]
    if temporary / stride % 3 == 0 {
      let action = Json::object({
        "kind": Json::string("activate"),
        "unit": Json::string(spare.unit),
        "origin": Json::string(spare.origin),
      })
      self.history.push({ action, base, temporary: temporary + stride, })
      self.visit(base, temporary + stride, active + 1, {
        extra: cost.extra + 2,
        peak: if active + 1 > cost.peak {
          active + 1
        } else {
          cost.peak
        },
        residence: cost.residence + active + 1,
      })
      ignore(self.history.pop())
    }
  }
}

///|
fn transition_report(
  original : Report,
  code : Int32,
  reason : String,
  cost : Cost?,
  actions : Array[Json],
  visited : Int32,
  pairs : Int32,
) -> Report {
  let steps = Json::array(actions)
  let price = cost.map(Cost::view).unwrap_or(@json.null)
  {
    code,
    summary: "Transition: \{reason}\nCost: \{price.stringify()}\nSteps: \{steps.stringify()}\n",
    data: Json::object({
      "schema": Json::string("ros2-qos-transition/v1"),
      "tool_version": Json::string(version),
      "exit_code": @json.to_json(code),
      "status": Json::string(reason),
      "optimal": @json.to_json(code == 0),
      "cost": price,
      "steps": steps,
      "states": @json.to_json(visited),
      "pair_checks": @json.to_json(pairs),
      "original": original.data,
    }),
  }
}

///|
fn read_spares(
  fields : Map[String, Json],
  old : Snapshot,
  new : Snapshot,
) -> Array[Spare] raise InputError {
  keys_allowed(
    fields,
    ["schema", "capacity", "sources", "max_states"],
    "options",
  )
  check_schema(fields, "ros2-qos-transition-options/v1", "options")
  let rows = list(field(fields, "sources", "options"), "sources")
  guard rows.length() <= 4 else {
    fail("sources", "at most four temporary publishers")
  }
  let identities : Map[String, Bool] = Map([])
  for snap in [old, new] {
    for _, endpoints in snap.units {
      for ep in endpoints {
        if ep.publisher && writer_gid(ep.gid) is Some(id) {
          identities[id] = true
        }
      }
    }
  }
  let spares : Array[Spare] = []
  for item in rows {
    let row = object(item, "sources")
    keys_allowed(row, ["unit", "origin", "publisher"], "sources")
    let unit = required_text(row, "unit", "sources")
    let origin = required_text(row, "origin", "sources")
    let writer = parse_endpoint(
      field(row, "publisher", "sources"),
      "publisher",
      old.deadlines,
    )
    if !writer.publisher ||
      old.units.contains(unit) ||
      old.units.contains(origin) ||
      spares.any(fn(t) { t.unit == unit || t.origin == origin }) {
      fail(
        "sources", "expected an independent publisher with unique unit and origin",
      )
    }
    if writer.gid is Some(_) {
      guard writer_gid(writer.gid) is Some(gid) && !identities.contains(gid) else {
        fail("sources", "invalid or reused writer GID")
      }
      identities[gid] = true
    }
    spares.push({ unit, origin, writer, })
  }
  spares.sort_by(fn(a, b) { a.unit.compare(b.unit) })
  spares
}

///|
/// First try existing actions; only a proven obstruction permits temporary publishers.
/// A partial search never authorizes automatic execution.
pub fn transition(
  old_text : String,
  new_text : String,
  plan_text : String,
  options_text : String,
) -> Report raise InputError {
  let original = suggest(old_text, new_text, plan_text)
  let options = object(parse_document(options_text, "options"), "options")
  let old = parse_snapshot(old_text, "old")
  let new = parse_snapshot(new_text, "new")
  let spares = read_spares(options, old, new)
  let capacity = match options.get("capacity") {
    Some(Number(x, ..)) if x == 0.0 => 0
    _ => integer_field(options, "capacity", "options", 4)
  }
  let limit = if options.contains("max_states") {
    integer_field(options, "max_states", "options", 50000)
  } else {
    50000
  }
  let zero : Cost = { extra: 0, peak: 0, residence: 0, }
  if original.code == 0 {
    let fields = object(original.data, "suggest")
    let candidate = parse_plan(fields["recommended_plan"].stringify())
    return transition_report(
      original,
      0,
      "original",
      Some(zero),
      candidate.actions.map(Action::view),
      0,
      0,
    )
  }
  if original.code == 2 {
    return transition_report(original, 2, "original_unknown", None, [], 0, 0)
  }
  if capacity == 0 || spares.is_empty() {
    return transition_report(original, 1, "infeasible", None, [], 0, 0)
  }
  let plan = parse_plan(plan_text)
  let layout = prepare(old, new, plan)
  if layout.units.length() > search_unit_limit {
    return transition_report(original, 2, "unit_limit", None, [], 0, 0)
  }
  let units = layout.units.copy()
  let strides = []
  let mut stride = 1
  for spare in spares {
    old.units[spare.unit] = [spare.writer]
    units.push(spare.unit)
    strides.push(stride)
    stride *= 3
  }
  plan.actions.sort_by(fn(a, b) { a.unit.compare(b.unit) })
  let search = search_group(old, new, plan, layout.units, search_pair_limit)
  let ctx : Transition = {
    search,
    units,
    spares,
    capacity,
    strides,
    labels: Map([]),
    history: [],
    best: None,
    route: [],
    visited: 0,
    limit,
    partial: false,
    stopped: false,
  }
  ctx.visit(0, 0, 0, zero) catch {
    PairLimit => {
      ctx.stopped = true
      search.remaining_pairs = 0
    }
  }
  let pairs = search_pair_limit - search.remaining_pairs
  let steps = ctx.route.map(fn(m) { m.action })
  if ctx.stopped || ctx.partial {
    let reason = if ctx.best is Some(_) {
      "feasible_unproven"
    } else if ctx.stopped {
      "budget"
    } else {
      "unknown"
    }
    return transition_report(
      original,
      2,
      reason,
      ctx.best,
      steps,
      ctx.visited,
      pairs,
    )
  }
  if ctx.best is None {
    return transition_report(
      original,
      1,
      "infeasible",
      None,
      [],
      ctx.visited,
      pairs,
    )
  }
  let mut budget = search_pair_limit
  for movement in ctx.route {
    let step = ctx.inspect(movement.base, movement.temporary, budget) catch {
      PairLimit =>
        return transition_report(
          original,
          2,
          "replay_budget",
          ctx.best,
          steps,
          ctx.visited,
          pairs,
        )
    }
    budget -= step.checked_pairs
    if step_status(step) != "pass" {
      fail("transition", "replay failed")
    }
  }
  transition_report(original, 0, "optimal", ctx.best, steps, ctx.visited, pairs)
}
