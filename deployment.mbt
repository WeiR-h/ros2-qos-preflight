///|
#derive(Eq)
priv enum Generation {
  Old
  Offline
  New
}

///|
priv enum ActionKind {
  Replace
  Stop
  Start
}

///|
priv struct Action {
  kind : ActionKind
  unit : String
}

///|
priv struct Deployment {
  units : Array[String]
  states : Array[Array[Generation]]
}

///|
fn Generation::label(self : Generation) -> String {
  match self {
    Old => "old"
    Offline => "offline"
    New => "new"
  }
}

///|
fn ActionKind::label(self : ActionKind) -> String {
  match self {
    Replace => "replace"
    Stop => "stop"
    Start => "start"
  }
}

///|
fn Action::view(self : Action) -> Json {
  Json::object({
    "kind": @json.to_json(self.kind.label()),
    "unit": @json.to_json(self.unit),
  })
}

///|
fn Action::upgraded(self : Action) -> String? {
  match self.kind {
    Replace | Start => Some(self.unit)
    Stop => None
  }
}

///|
fn update_generation(
  state : Generation,
  action : Action,
  path : String,
) -> Generation raise InputError {
  match (state, action.kind) {
    (Old, Replace) | (Offline, Start) => New
    (Old, Stop) => Offline
    (_, Start) =>
      fail(path, "start requires a preceding stop for " + action.unit)
    (_, Stop) =>
      fail(
        path,
        "stop requires the old version to be active for " + action.unit,
      )
    (_, Replace) =>
      fail(path, "duplicate unit or invalid replace for " + action.unit)
  }
}

///|
fn prepare(
  old : Snapshot,
  new : Snapshot,
  plan : Plan,
  path~ : String = "plan",
) -> Deployment raise InputError {
  if old.deadlines != new.deadlines {
    fail("snapshots.schema", "use the same policy schema for both snapshots")
  }
  if old.environment != new.environment {
    fail(
      "snapshots.environment", "distro, RMW, domain_id and config_id must match",
    )
  }
  let units = []
  for id, _ in old.units {
    units.push(id)
  }
  units.sort()
  let positions : Map[String, Int32] = Map([])
  for index, id in units {
    positions[id] = index
  }
  for rule in plan.precedence {
    if !positions.contains(rule.before) ||
      !positions.contains(rule.after) ||
      !new.units.contains(rule.before) ||
      !new.units.contains(rule.after) {
      fail(
        path + ".precedence",
        "unknown unit in \{rule.before} before \{rule.after}",
      )
    }
  }
  let states = [Array::make(units.length(), Old)]
  for i, action in plan.actions {
    let location = "\{path}.steps[\{i}]"
    guard positions.get(action.unit) is Some(position) &&
      new.units.contains(action.unit) else {
      fail(
        location,
        "unit absent from a snapshot: " +
        action.unit +
        " (use an empty endpoint list for additions/removals)",
      )
    }
    let next = states[i].copy()
    for rule in plan.precedence {
      if rule.after == action.unit && next[positions[rule.before]] != New {
        fail(
          location,
          "precedence requires \{rule.before} to be new before changing \{rule.after}",
        )
      }
    }
    next[position] = update_generation(next[position], action, location)
    states.push(next)
  }
  if units.length() != new.units.length() ||
    states[states.length() - 1].any(fn(g) { g != New }) {
    fail(
      path + ".steps",
      "plan must advance every unit to new, with matching snapshot unit IDs",
    )
  }
  for req in plan.required {
    if !has_subscription(old, req.unit, req.endpoint) &&
      !has_subscription(new, req.unit, req.endpoint) {
      fail(
        path + ".required",
        "subscription absent from both snapshots: " +
        req.unit +
        "/" +
        req.endpoint,
      )
    }
    match req.publisher_unit {
      Some(id) if !positions.contains(id) =>
        fail(path + ".required", "unknown publisher_unit " + id)
      _ => ()
    }
  }
  { units, states, }
}
