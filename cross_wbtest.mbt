///|
/// Two generations that cannot be exchanged one at a time. The late joiner
/// needs transient-local data. Its predecessor needs reliable transport.
fn crossed_input(
  complete~ : Bool = true,
  minimum~ : Int32 = 1,
  pinned~ : Bool = false,
) -> (String, String, String) raise {
  fn graph(r : Reliability, d : Durability) -> String raise {
    let tx : Port = {
      id: "output",
      node: "/camera",
      direction: Publisher,
      topic: "/demo/scan",
      message_type: "std_msgs/msg/String",
      type_hash: Some(
        "RIHS01_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
      ),
      gid: None,
      reliability: Some(r),
      durability: Some(d),
      deadline: None,
    }
    let rx = { ..tx, id: "input", node: "/consumer", direction: Subscription, }
    snapshot(
      "cross",
      84,
      "preflight",
      [("camera", [tx]), ("consumer", [rx])],
      complete~,
    )
  }
  let need : Need = {
    unit: "consumer",
    endpoint: "input",
    minimum,
    publisher: if pinned {
      Some("camera")
    } else {
      None
    },
  }
  let plan = rollout(
    [ReplaceUnit("camera"), ReplaceUnit("consumer")],
    [need],
    required_only=true,
  )
  (graph(Reliable, Volatile), graph(BestEffort, TransientLocal), plan)
}

///|
fn temporary_writer(capacity~ : Int32 = 1, max_states~ : Int32 = 512) -> String {
  let options : Json = {
    "schema": "ros2-qos-transition-options/v1",
    "capacity": @json.to_json(capacity),
    "max_states": @json.to_json(max_states),
    "sources": [
      {
        "unit": "relay",
        "origin": "relay",
        "publisher": {
          "id": "output",
          "node": "/relay",
          "direction": "publisher",
          "topic": "/demo/scan",
          "message_type": "std_msgs/msg/String",
          "type_hash": "RIHS01_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
          "reliability": "RELIABLE",
          "durability": "TRANSIENT_LOCAL",
        },
      },
    ],
  }
  options.stringify()
}

///|
test "the first interruption is in the mixed generation" {
  let (a, b, p) = crossed_input()
  let result = analyze(a, b, p)
  assert_eq(result.first_required_loss(), Some(1))
  assert_true(result.verdict() == Fail)
  guard result.first_impact() is Some(hit) else {
    fail("contract", "missing first impact")
  }
  assert_eq(hit.endpoint, "input")
  assert_eq(hit.policy, Some("reliability"))
}

///|
test "neither order works without a temporary source" {
  let (a, b, p) = crossed_input()
  let result = suggest(a, b, p)
  assert_true(result.verdict() == Fail)
  guard result.data is Object(m) else { fail("contract", "missing report") }
  assert_true(m["status"] is String("blocked"))
  assert_true(m["recommended_plan"] is Null)
}

///|
test "one relay covers the entire change and is withdrawn last" {
  let (a, b, p) = crossed_input()
  let result = transition(a, b, p, temporary_writer())
  assert_true(result.verdict() == Pass)
  guard result.data is Object(m) &&
    m["steps"] is Array(actions) &&
    m["cost"] is Object(cost) else {
    fail("contract", "missing cost or route")
  }
  assert_true(m["status"] is String("optimal"))
  assert_eq(cost["extra"].stringify(), "2")
  assert_eq(cost["peak"].stringify(), "1")
  assert_eq(cost["residence"].stringify(), "3")
  let wanted = [
    ("activate", "relay"),
    ("replace", "camera"),
    ("replace", "consumer"),
    ("withdraw", "relay"),
  ]
  assert_eq(actions.length(), wanted.length())
  for i, action in actions {
    guard action is Object(row) &&
      row["kind"] is String(kind) &&
      row["unit"] is String(unit) else {
      fail("contract", "invalid move")
    }
    assert_eq(kind, wanted[i].0)
    assert_eq(unit, wanted[i].1)
  }
}

///|
test "no temporary capacity keeps a valid, blocked request infeasible" {
  let (a, b, p) = crossed_input()
  let answer = transition(a, b, p, temporary_writer(capacity=0))
  assert_true(answer.verdict() == Fail)
  guard answer.data is Object(m) else { fail("contract", "no answer") }
  assert_true(m["status"] is String("infeasible"))
}

///|
test "a pinned camera cannot be replaced by an anonymous backup" {
  let (a, b, p) = crossed_input(pinned=true)
  let answer = transition(a, b, p, temporary_writer())
  assert_true(answer.verdict() == Fail)
}

///|
test "a two-source minimum cannot be satisfied by inventing a writer" {
  let (a, b, p) = crossed_input(minimum=2)
  assert_eq(analyze(a, b, p).first_required_loss(), Some(0))
  assert_true(transition(a, b, p, temporary_writer()).verdict() == Fail)
}

///|
test "incomplete discovery cannot justify a transition" {
  let (a, b, p) = crossed_input(complete=false)
  assert_true(transition(a, b, p, temporary_writer()).verdict() == Unknown)
}

///|
test "a search cut off after one state does not prove infeasibility" {
  let (a, b, p) = crossed_input()
  let answer = transition(a, b, p, temporary_writer(max_states=1))
  assert_true(answer.verdict() == Unknown)
  guard answer.data is Object(m) else { fail("contract", "missing report") }
  assert_true(m["status"] is String("budget"))
}

///|
test "an already safe order does not activate a spare" {
  let (a, _, p) = crossed_input()
  let answer = transition(a, a, p, temporary_writer())
  assert_true(answer.verdict() == Pass)
  guard answer.data is Object(m) && m["cost"] is Object(cost) else {
    fail("contract", "missing cost")
  }
  for key in ["extra", "peak", "residence"] {
    assert_eq(cost[key].stringify(), "0")
  }
}

///|
test "an invalid origin declaration cannot produce a verdict" {
  let (a, b, p) = crossed_input()
  let bad = temporary_writer().replace(
    old="\"origin\":\"relay\"",
    new="\"origin\":\"\"",
  )
  let message = try {
    ignore(transition(a, b, p, bad))
    ""
  } catch {
    err => err.message()
  }
  assert_true(message.contains("origin"))
}
