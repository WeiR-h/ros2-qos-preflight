///|
/// Exhaust every valid interleaving. The reference uses only overlap of two
/// offline intervals, independently of the search state encoding.
test "30 interleavings times two independent-source thresholds" {
  let writer = test_endpoint(true, 0).endpoint
  let reader = test_endpoint(false, 0).endpoint
  let snapshot : Snapshot = {
    deadlines: false,
    environment: {
      distro: "jazzy",
      rmw: "rmw_fastrtps_cpp",
      domain_id: 82,
      config_id: "test",
    },
    source: "fixture",
    complete: true,
    units: { "left": [writer], "right": [writer], "monitor": [reader] },
  }
  let mut legal = 0
  let mut valid = 0
  for i in 0..<5 {
    for j in (i + 1)..<5 {
      for k in 0..<5 {
        for l in (k + 1)..<5 {
          if i == k || i == l || j == k || j == l {
            continue
          }
          legal += 1
          let actions : Array[Action] = Array::make(5, {
            kind: Replace,
            unit: "monitor",
          })
          actions[i] = { kind: Stop, unit: "left", }
          actions[j] = { kind: Start, unit: "left", }
          actions[k] = { kind: Stop, unit: "right", }
          actions[l] = { kind: Start, unit: "right", }
          for minimum in 1..<3 {
            let req : Requirement = {
              unit: "monitor",
              endpoint: "sensor",
              min_publisher_units: minimum,
              publisher_unit: None,
            }
            let plan : Plan = {
              actions,
              required: [req],
              precedence: [],
              required_only: false,
            }
            let states = prepare(snapshot, snapshot, plan)
            let result = replay(snapshot, snapshot, plan, states)
            let expected = if minimum == 2 {
              Some((if i < k { i } else { k }) + 1)
            } else if j < k || l < i {
              None
            } else {
              Some((if i > k { i } else { k }) + 1)
            }
            assert_eq(result.report.first_required_loss(), expected)
            if result.report.code == 0 {
              valid += 1
            }
          }
        }
      }
    }
  }
  assert_eq(legal, 30)
  assert_eq(valid, 10)
}
