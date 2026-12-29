///|
/// Independent permutation generator for small reference sets only.
/// Bounded here, so no deployment data can trigger factorial enumeration.
fn permutations(names : Array[String]) -> Array[Array[String]] {
  guard names.length() <= 5 else { abort("reference set too large") }
  let order = []
  let result = []
  fn walk() -> Unit {
    if order.length() == names.length() {
      result.push(order.copy())
      return
    }
    for key in names {
      if !order.contains(key) {
        order.push(key)
        walk()
        ignore(order.pop())
      }
    }
  }
  walk()
  result
}

///|
fn earlier(order : Array[String], left : String, right : String) -> Bool {
  guard order.contains(left) && order.contains(right) else {
    abort("missing operation")
  }
  for item in order {
    if item == left {
      return true
    }
    if item == right {
      return false
    }
  }
  false
}

///|
fn strings(doc : Json, path : String) -> Array[String] {
  items(doc, path).map(fn(x) {
    guard x is String(s) else { abort("expected a name") }
    s
  })
}

///|
fn proposal(old : Json, next : Json, plan : Json, code : Int32) -> Json {
  call(old, next, plan, code, op="suggest")
}

///|
fn endpoints(doc : Json, name : String) -> Array[Json] {
  let units = items(doc, "units").filter(fn(row) {
    string_field(row, "id") == name
  })
  guard units.length() == 1 else { abort("expected exactly one unit " + name) }
  items(units[0], "endpoints")
}

///|
fn policy_pair(port : Json) -> Json {
  [field(port, "reliability"), field(port, "durability")]
}

///|
/// Ground truth uses rclpy's archived table, independently of MoonBit's
/// compatibility logic. Compare all required subscriptions at every stage.
fn lookup_table() -> Map[(String, String), String] {
  guard parse_doc(read_fixture("evidence/four-unit-oracle")) is Array(rows) else {
    abort("rclpy table missing")
  }
  let table = Map([])
  for row in rows {
    let key = (
      field(row, "offered").stringify(),
      field(row, "requested").stringify(),
    )
    guard !table.contains(key) else { abort("duplicate rclpy oracle row") }
    table[key] = match string_field(row, "rclpy") {
      "OK" => "matched"
      "ERROR" => "unavailable"
      _ => abort("unexpected rclpy status")
    }
  }
  guard table.length() == 16 &&
    table.values().any(fn(x) { x == "unavailable" }) &&
    table.values().any(fn(x) { x == "matched" }) else {
    abort("incomplete rclpy oracle")
  }
  table
}

///|
fn named_route(rule : Json) -> (String, String, String) {
  (
    string_field(rule, "unit"),
    string_field(rule, "endpoint"),
    string_field(rule, "publisher_unit"),
  )
}

///|
fn order_matrix() -> Json {
  let old = example("four-unit/old")
  let next = example("four-unit/new")
  let plan = example("four-unit/original-plan")
  let rules = items(plan, "required")
  let names = strings(plan, "steps")
  let table = lookup_table()
  guard rules.length() == 3 &&
    names.length() == 4 &&
    !object_copy(plan).contains("precedence") else {
    abort("expected four independent replacement choices")
  }
  expect(old, "complete", true)
  expect(next, "complete", true)
  expect(next, "environment", field(old, "environment"))
  fn reference(done : Array[String]) -> Map[(String, String, String), String] {
    fn ports(name : String) -> Array[Json] {
      endpoints(if done.contains(name) { next } else { old }, name)
    }
    let truth = Map([])
    for rule in rules {
      let key = named_route(rule)
      let (reader, id, writer) = key
      let minimum = object_copy(rule)
        .get("min_publisher_units")
        .unwrap_or(@json.to_json(1))
      guard minimum.stringify() == "1" else { abort("unexpected writer count") }
      let rx = ports(reader).filter(fn(ep) {
        string_field(ep, "direction") == "subscription" &&
        string_field(ep, "id") == id
      })
      guard rx.length() == 1 else { abort("expected one subscription") }
      let tx = ports(writer).filter(fn(ep) {
        string_field(ep, "direction") == "publisher" &&
        string_field(ep, "topic") == string_field(rx[0], "topic")
      })
      guard tx.length() == 1 && string_field(tx[0], "type_hash") != "" else {
        abort("unbound publisher")
      }
      for name in ["message_type", "type_hash"] {
        expect(tx[0], name, field(rx[0], name))
      }
      truth[key] = table[(
          policy_pair(tx[0]).stringify(),
          policy_pair(rx[0]).stringify(),
        )]
    }
    truth
  }
  let passed = []
  let histogram : Map[String, Int32] = Map([])
  let mut checks = 0
  for order in permutations(names) {
    let stages = []
    let mut first = None
    for index in 0..<5 {
      let truth = reference(order[:index].to_owned())
      if first is None && truth.values().any(fn(x) { x == "unavailable" }) {
        first = Some(index)
      }
      stages.push(truth)
    }
    let job = put(plan, "steps", @json.to_json(order))
    let result = call(old, next, job, if first is None { 0 } else { 1 })
    expect(result, "steps.0.status", "pass")
    expect(result, "steps.4.status", "pass")
    guard items(result, "steps").length() == 5 else {
      abort("stage count mismatch")
    }
    for index, truth in stages {
      let actual = items(result, "steps." + index.to_string() + ".required")
      guard actual.length() == truth.length() else {
        abort("unexpected number of routes")
      }
      for row in actual {
        let key = named_route(row)
        expect(row, "status", Json::string(truth[key]))
        truth.remove(key)
        checks += 1
      }
      guard truth.is_empty() else { abort("omitted a subscription") }
    }
    match first {
      None => {
        expect(result, "first_required_loss", Json::null())
        passed.push(order)
      }
      Some(n) => {
        expect(result, "first_required_loss", @json.to_json(n))
        let key = n.to_string()
        histogram[key] = histogram.get(key).unwrap_or(0) + 1
      }
    }
  }
  guard histogram.length() == 2 &&
    histogram["1"] == 18 &&
    histogram["2"] == 4 &&
    passed.length() == 2 &&
    checks == 360 else {
    abort("unexpected four-unit results")
  }
  let selected = proposal(old, next, plan, 0)
  guard passed.contains(strings(selected, "recommended_plan.steps")) else {
    abort("unsafe selected order")
  }
  {
    "source": "offline snapshots and archived rclpy profile table",
    "orders": 24,
    "first_required_loss": @json.to_json(histogram),
    "valid_orders": @json.to_json(passed),
    "subscription_checks_including_repeated_states": @json.to_json(checks),
  }
}

///|
fn labels(plan : Json) -> Array[String] {
  items(plan, "steps").map(fn(s) {
    string_field(s, "kind") + ":" + string_field(s, "unit")
  })
}

///|
/// Here both writers remain QoS compatible. Count the active lifetimes only.
fn restart_matrix() -> Json {
  let old = example("restart/old")
  let next = example("restart/new")
  let plan = example("restart/both-down")
  let legal = permutations(labels(plan)).filter(fn(order) {
    earlier(order, "stop:left", "start:left") &&
    earlier(order, "stop:right", "start:right")
  })
  guard legal.length() == 30 else { abort("restart order count mismatch") }
  expect(call(old, next, plan, 1), "first_required_loss", 2)
  let stats = Map([])
  for minimum in [1, 2] {
    let safe = legal.filter(fn(order) {
      let mut active = 2
      for label in order {
        if label.has_prefix("stop:") {
          active -= 1
        }
        if label.has_prefix("start:") {
          active += 1
        }
        if active < minimum {
          return false
        }
      }
      true
    })
    let count = if minimum == 1 { 10 } else { 0 }
    guard safe.length() == count else { abort("wrong restart interval count") }
    let need = put(
      put(field(plan, "required.0"), "publisher_unit", Json::null()),
      "min_publisher_units",
      @json.to_json(minimum),
    )
    let job = put(plan, "required", [need])
    let result = proposal(old, next, job, if safe.is_empty() { 1 } else { 0 })
    expect(result, "metrics.possible_states", 18)
    if safe.is_empty() {
      expect(result, "recommended_plan", Json::null())
      expect(result, "reason", "no_order_without_known_failure")
      guard items(result, "examples_of_rejected_states").any(fn(row) {
        items(row, "offline").is_empty() &&
        string_field(row, "attempted_action.kind") == "stop"
      }) else {
        abort("missing stop counterexample")
      }
    } else {
      let selected = field(result, "recommended_plan")
      expect(selected, "schema", "ros2-qos-plan/v2")
      let req = field(selected, "required.0")
      let normalized = if object_copy(req).contains("min_publisher_units") {
        req
      } else {
        put(req, "min_publisher_units", 1)
      }
      guard normalized.equal(need) &&
        items(selected, "required").length() == 1 &&
        safe.contains(labels(selected)) else {
        abort("restart suggestion violates required identities")
      }
      expect(call(old, next, selected, 0), "first_required_loss", Json::null())
    }
    let row : Json = {
      "valid": @json.to_json(safe.length()),
      "legal": @json.to_json(legal.length()),
    }
    stats[minimum.to_string()] = row
  }
  let rule : Json = [{ "before": "right", "after": "monitor" }]
  let limited = proposal(old, next, put(plan, "precedence", rule), 0)
  let choice = field(limited, "recommended_plan")
  expect(choice, "precedence", rule)
  guard earlier(labels(choice), "start:right", "replace:monitor") else {
    abort("restart precedence lost")
  }
  ignore(call(old, next, choice, 0))
  let uncertain = proposal(put(old, "complete", false), next, plan, 2)
  expect(uncertain, "reason", "unresolved_qos")
  expect(uncertain, "recommended_plan", Json::null())
  Json::object(stats)
}
