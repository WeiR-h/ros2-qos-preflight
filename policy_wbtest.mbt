///|
fn test_endpoint(publisher : Bool, bits : Int32) -> ActiveEndpoint {
  let endpoint : Endpoint = {
    id: "sensor",
    node: "/sensor",
    publisher,
    topic: "/reading",
    message_type: "sensor_msgs/msg/Temperature",
    type_hash: Some(
      "RIHS01_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    ),
    gid: None,
    deadline_ns: None,
    reliability: Some(if bits % 2 == 1 { "RELIABLE" } else { "BEST_EFFORT" }),
    durability: Some(if bits >= 2 { "TRANSIENT_LOCAL" } else { "VOLATILE" }),
  }
  { unit: "fixture", generation: "old", source: "test", endpoint, }
}

///|
test "all 16 directional reliability and durability pairs" {
  for offered in 0..<4 {
    for requested in 0..<4 {
      let actual = pair_status(
        pair_issues(
          test_endpoint(true, offered),
          test_endpoint(false, requested),
        ),
      )
      let compatible = (offered & requested) == requested
      assert_eq(actual, if compatible { "matched" } else { "unavailable" })
    }
  }
}

///|
test "missing type evidence cannot prove compatibility or erase a known conflict" {
  let p = test_endpoint(true, 0)
  let unknown = { ..p, endpoint: { ..p.endpoint, type_hash: None, }, }
  assert_eq(
    pair_status(pair_issues(unknown, test_endpoint(false, 0))),
    "unresolved",
  )
  assert_eq(
    pair_status(pair_issues(unknown, test_endpoint(false, 1))),
    "unavailable",
  )
}

///|
test "replay keeps offline distinct from replace and rejects a second start" {
  let stop : Action = { kind: Stop, unit: "a", }
  let start : Action = { kind: Start, unit: "a", }
  let middle = update_generation(Old, stop, "test")
  assert_true(middle == Offline)
  let last = update_generation(middle, start, "test")
  assert_true(last == New)
  let invalid = Some(update_generation(last, start, "test")) catch { _ => None }
  assert_true(invalid is None)
}

///|
test "normalize nonzero Fast DDS writer identities only" {
  assert_true(writer_gid(Some("00000000000000000000000000000000")) is None)
  assert_true(writer_gid(Some("not-a-gid")) is None)
  assert_true(writer_gid(None) is None)
  assert_true(
    writer_gid(Some("0123456789ABCDEF0123456789abcdef")) ==
    Some("0123456789abcdef0123456789abcdef"),
  )
}

///|
test "deadline matching uses exact nanosecond order including values above 2^53" {
  for
    row in [
      ("default", "default", "matched"),
      ("1", "default", "matched"),
      ("default", "1", "unavailable"),
      ("10", "9", "unavailable"),
      ("9", "10", "matched"),
      ("20", "20", "matched"),
      ("9007199254740993", "9007199254740992", "unavailable"),
      ("unknown", "1", "unresolved"),
      ("1", "unknown", "unresolved"),
    ] {
    let (a, b, expected) = row
    let tx = test_endpoint(true, 1)
    let rx = test_endpoint(false, 1)
    let issues = pair_issues(
      { ..tx, endpoint: { ..tx.endpoint, deadline_ns: Some(a), }, },
      { ..rx, endpoint: { ..rx.endpoint, deadline_ns: Some(b), }, },
    )
    assert_eq(pair_status(issues), expected)
  }
}
