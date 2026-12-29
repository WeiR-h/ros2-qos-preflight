///|
/// Extend the independent four-unit experiment with isolated heartbeats.
fn disconnected() -> Json {
  let mut a = example("four-unit/old")
  let mut b = example("four-unit/new")
  let mut plan = example("four-unit/original-plan")
  for i in 0..<16 {
    let id = "idle" + i.to_string()
    let unit : Json = {
      "id": Json::string(id),
      "endpoints": [
        {
          "id": "heartbeat",
          "node": Json::string("/" + id),
          "topic": Json::string("/independent/" + id),
          "direction": "publisher",
          "message_type": "std_msgs/msg/String",
          "reliability": "RELIABLE",
          "durability": "VOLATILE",
        },
      ],
    }
    a = append(a, "units", unit)
    b = append(b, "units", unit)
    plan = append(plan, "steps", Json::string(id))
  }
  let result = proposal(a, b, plan, 0)
  let metrics = field(result, "metrics")
  expect(metrics, "skipped_independent_units", 16)
  expect(metrics, "states_evaluated", 8)
  expect(metrics, "pair_checks", 24)
  expect(metrics, "replay_pair_checks", 63)
  let choice = field(result, "recommended_plan")
  let actions = strings(plan, "steps")
  guard items(result, "replayed.steps").length() == 21 &&
    strings(choice, "steps")[4:].to_owned() == actions[4:].to_owned() else {
    abort("independent action moved")
  }
  ignore(call(a, b, choice, 0))
  let rules : Array[Json] = []
  for i in 1..<actions.length() {
    rules.push({
      "before": Json::string(actions[i - 1]),
      "after": Json::string(actions[i]),
    })
  }
  let linked = put(plan, "precedence", Json::array(rules))
  expect(proposal(a, b, linked, 2), "reason", "unit_limit")
  expect(
    proposal(put(a, "complete", false), b, plan, 2),
    "reason",
    "unit_limit",
  )
  metrics
}

///|
fn fanout(size : Int32) -> (Json, Json, Json) {
  let receivers = Array::makei(size - 1, fn(i) { "sink" + i.to_string() })
  fn graph(doc : Json) -> Json {
    let units = [field(doc, "units.0")]
    for id in receivers {
      let rx = put(
        field(doc, "units.1.endpoints.0"),
        "node",
        Json::string("/" + id),
      )
      units.push({ "id": Json::string(id), "endpoints": [rx] })
    }
    put(doc, "units", Json::array(units))
  }
  let required : Array[Json] = []
  for name in receivers {
    required.push({ "unit": Json::string(name), "endpoint": "input" })
  }
  let order = receivers.copy()
  order.push("camera")
  let job : Json = {
    "schema": "ros2-qos-plan/v1",
    "steps": @json.to_json(order),
    "required": Json::array(required),
  }
  (graph(example("old")), graph(example("new")), job)
}

///|
/// Independently compute which shared-topic permutations keep all readers
/// supplied. With these explicit profiles the writer must upgrade first.
fn shared_topic() -> (Json, Json) {
  let (a, b, p) = fanout(5)
  let candidates = permutations(strings(p, "steps"))
  let safe = candidates.filter(fn(order) { order[0] == "camera" })
  guard candidates.length() == 120 && safe.length() == 24 else {
    abort("incorrect fanout oracle")
  }
  expect(proposal(a, b, p, 0), "recommended_plan.steps", @json.to_json(safe[0]))
  let (before, after, job) = fanout(10)
  let large = proposal(before, after, job, 0)
  expect(large, "metrics.states_evaluated", 20)
  expect(large, "metrics.pair_checks", 180)
  expect(large, "metrics.replay_pair_checks", 99)
  ignore(call(before, after, field(large, "recommended_plan"), 0))
  let (left, right, wide) = fanout(11)
  let capped = proposal(left, right, wide, 2)
  expect(capped, "reason", "unit_limit")
  expect(capped, "recommended_plan", Json::null())
  (field(large, "metrics"), @json.to_json([candidates.length(), safe.length()]))
}

///|
/// The receiver cannot be moved while both writers remain on the old topic.
fn topic_migration() -> Json {
  let old = example("old")
  let spare = put(field(old, "units.0.endpoints.0"), "node", "/backup")
  let a = append(old, "units", { "id": "backup", "endpoints": [spare] })
  let archived = put(a, "units.0.endpoints.0.topic", "/archive")
  let moved = put(archived, "units.1.endpoints.0.topic", "/migrated")
  let b = put(moved, "units.2.endpoints.0.topic", "/migrated")
  let plan = put(example("camera-first"), "steps", [
    "camera", "backup", "consumer",
  ])
  let decision = proposal(a, b, plan, 0)
  let choice = field(decision, "recommended_plan")
  expect(choice, "steps", ["backup", "consumer", "camera"])
  ignore(call(a, b, choice, 0))
  field(choice, "steps")
}

///|
fn linked_pairs() -> Json {
  let mut a = example("four-unit/old")
  let mut b = example("four-unit/new")
  let mut plan = example("four-unit/original-plan")
  let before = example("old")
  let after = example("new")
  for i in 0..<8 {
    let tx = "cam" + i.to_string()
    let rx = "sink" + i.to_string()
    fn pair(doc : Json, source : Json) -> Json {
      let mut result = doc
      for j, id in [tx, rx] {
        let port = field(source, "units." + j.to_string() + ".endpoints.0")
        let named = put(port, "node", Json::string("/" + id))
        let ep = put(named, "topic", Json::string("/pair" + i.to_string()))
        result = append(result, "units", {
          "id": Json::string(id),
          "endpoints": [ep],
        })
      }
      result
    }
    a = pair(a, before)
    b = pair(b, after)
    plan = append(plan, "required", {
      "unit": Json::string(rx),
      "endpoint": "input",
      "publisher_unit": Json::string(tx),
    })
    plan = append(
      append(plan, "steps", Json::string(rx)),
      "steps",
      Json::string(tx),
    )
  }
  let result = proposal(a, b, plan, 0)
  let metrics = field(result, "metrics")
  let sizes = items(metrics, "component_sizes")
  guard sizes.length() == 9 &&
    sizes.filter(fn(n) { n.stringify() == "2" }).length() == 8 &&
    sizes.filter(fn(n) { n.stringify() == "4" }).length() == 1 else {
    abort("component partition mismatch")
  }
  expect(metrics, "skipped_independent_units", 0)
  expect(metrics, "replay_pair_checks", 231)
  for stage in items(result, "replayed.steps") {
    expect(stage, "status", "pass")
    guard items(stage, "required").length() == 11 else {
      abort("required route missing")
    }
  }
  ignore(call(a, b, field(result, "recommended_plan"), 0))
  metrics
}

///|
fn replay_ceiling() -> Unit {
  let mut heavy = example("old")
  for i in 0..<2 {
    let path = "units." + i.to_string() + ".endpoints"
    let ports = items(heavy, path).copy()
    for j in 0..<29 {
      ports.push(put(ports[0], "id", Json::string("copy" + j.to_string())))
    }
    heavy = put(heavy, path, Json::array(ports))
  }
  let mut plan = example("camera-first")
  for i in 0..<55 {
    let name = Json::string("empty" + i.to_string())
    heavy = append(heavy, "units", { "id": name, "endpoints": [] })
    plan = append(plan, "steps", name)
  }
  let result = proposal(heavy, heavy, plan, 2)
  expect(result, "reason", "replay_budget")
  expect(result, "recommended_plan", Json::null())
}

///|
/// Two independent pairs, changing reliability in opposite directions.
fn independent_orders() -> Json {
  let names = ["r1", "r2", "w1", "w2"]
  fn graph(updated : Bool) -> Json {
    let doc = example("old")
    let units : Array[Json] = []
    for name in names {
      let writer = name.has_prefix("w")
      let channel = if name == "r1" || name == "w1" { "1" } else { "2" }
      let strong = updated == (channel == "1")
      let base = field(
        doc,
        if writer {
          "units.0.endpoints.0"
        } else {
          "units.1.endpoints.0"
        },
      )
      let port = put(
        put(base, "node", Json::string("/" + name)),
        "topic",
        Json::string("/channel" + channel),
      )
      let ep = put(
        port,
        "reliability",
        if strong {
          Json::string("RELIABLE")
        } else {
          Json::string("BEST_EFFORT")
        },
      )
      units.push({ "id": Json::string(name), "endpoints": [ep] })
    }
    put(doc, "units", Json::array(units))
  }
  let a = graph(false)
  let b = graph(true)
  let need : Json = { "unit": "r1", "endpoint": "input" }
  let base : Json = {
    "schema": "ros2-qos-plan/v1",
    "steps": @json.to_json(names),
    "required": [need],
  }
  let all = permutations(names)
  let counts = []
  for
    rules in [
      [],
      [("r1", "w1")],
      [("w2", "r2")],
      [("w1", "w2")],
      [("w1", "w2"), ("r2", "r1")],
    ] {
    let legal = all.filter(fn(order) {
      rules.iter().all(fn(pair) { earlier(order, pair.0, pair.1) })
    })
    let safe = legal.filter(fn(order) {
      earlier(order, "w1", "r1") && earlier(order, "r2", "w2")
    })
    let links : Array[Json] = []
    for pair in rules {
      links.push({
        "before": Json::string(pair.0),
        "after": Json::string(pair.1),
      })
    }
    let plan = put(
      put(base, "steps", @json.to_json(legal[0])),
      "precedence",
      Json::array(links),
    )
    let job = append(plan, "required", { "unit": "r2", "endpoint": "input" })
    let report = proposal(a, b, job, if safe.is_empty() { 1 } else { 0 })
    if safe.is_empty() {
      expect(report, "recommended_plan", Json::null())
    } else {
      guard safe.contains(strings(report, "recommended_plan.steps")) else {
        abort("invalid independent ordering")
      }
      if rules.is_empty() {
        expect(report, "metrics.component_sizes", [2, 2])
      }
    }
    counts.push([legal.length(), safe.length()])
  }
  let bad = put(
    put(a, "units.1.endpoints.0.reliability", "RELIABLE"),
    "units.3.endpoints.0.reliability",
    "BEST_EFFORT",
  )
  expect(proposal(bad, b, base, 1), "reason", "no_order_without_known_failure")
  let unsure = put(a, "units.1.endpoints.0.type_hash", Json::null())
  expect(proposal(unsure, b, base, 2), "reason", "unresolved_qos")
  let spare : Json = { "id": "spare", "endpoints": [] }
  let explicit = put(put(base, "schema", "ros2-qos-plan/v2"), "steps", [
    { "kind": "stop", "unit": "spare" },
    { "kind": "replace", "unit": "r1" },
    { "kind": "replace", "unit": "r2" },
    { "kind": "start", "unit": "spare" },
    { "kind": "replace", "unit": "w1" },
    { "kind": "replace", "unit": "w2" },
  ])
  let fixed = proposal(
    append(a, "units", spare),
    append(b, "units", spare),
    explicit,
    0,
  )
  for path in ["steps.0", "steps.3"] {
    expect(fixed, "recommended_plan." + path, field(explicit, path))
  }
  @json.to_json(counts)
}

///|
fn scaling_checks() -> Json {
  let (shared, orders) = shared_topic()
  replay_ceiling()
  {
    "metrics": disconnected(),
    "groups_with_subscriptions": linked_pairs(),
    "exhaustive_legal_and_valid": independent_orders(),
    "shared_topic": shared,
    "fanout_orders": orders,
    "migration": topic_migration(),
  }
}
