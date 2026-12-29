///|
/// Replay an archived five-stage Jazzy experiment, then change one piece
/// of evidence at a time. Never treat the archive as a live authorization.
fn history_checks() -> Json {
  let a = example("history/old")
  let b = example("history/new")
  let plan = example("history/plan")
  let options = example("history/options")
  let trace = example("history/history")
  fn check(doc : Json, code : Int32, reason : String, stage : Json) -> Unit {
    let report = call(a, b, plan, code, op="audit-history", extra={
      "options": options,
      "history": doc,
    })
    expect(report, "offline_only", true)
    expect(report, "expected_stages", 5)
    expect(report, "reason", Json::string(reason))
    expect(report, "first_problem", stage)
    if code == 0 {
      expect(report, "status", "verified")
      expect(report, "audited_stages", 5)
      expect(report, "coverage.between_windows_ms", 309)
      expect(report, "coverage.largest_gap_ms", 86)
      expect(report, "coverage.observed_ms", 987)
      expect(report, "transition.steps.3.kind", "withdraw")
    }
  }
  check(trace, 0, "all_stages_verified", Json::null())
  let rows = items(trace, "stages")
  guard rows.length() == 5 else { abort("expected five observations") }
  for i in 0..<5 {
    check(
      put(trace, "stages", Json::array(rows[:i].to_owned())),
      2,
      "missing_stage",
      @json.to_json(i),
    )
  }
  check(append(trace, "stages", rows[4]), 1, "extra_stage", 5)
  check(
    put(trace, "stages.0.action", field(rows[1], "action")),
    1,
    "unexpected_action",
    0,
  )
  check(
    put(trace, "stages.2.action", field(rows[3], "action")),
    1,
    "unexpected_action",
    2,
  )
  check(put(trace, "stages.4.action.unit", "other"), 1, "unexpected_action", 4)
  check(
    put(trace, "stages.2.window.start_ms", field(rows[1], "window.start_ms")),
    2,
    "invalid_chronology",
    2,
  )
  check(
    put(trace, "stages.2.snapshot", field(rows[1], "snapshot")),
    2,
    "unbound_snapshot",
    2,
  )
  check(
    put(trace, "stages.2.window.routes.0.sources.0.origin", "unapproved"),
    1,
    "unexpected_origin",
    2,
  )
  check(
    put(trace, "stages.2.window.routes.0.sources.0.received", []),
    1,
    "stage_check",
    2,
  )
  rejected(a, b, plan, "unexpected field", op="audit-history", extra={
    "options": options,
    "history": put(trace, "stages.1.forced_pass", true),
  })
  { "verified": 1, "truncated": 5, "controls": 9, "offline_only": true }
}
