///|
/// Keep the first decisive stage and the original audit details for diagnosis.
/// Historical evidence never authorizes an operation on a live robot.
fn history_result(
  code : Int32,
  reason : String,
  index : Int32?,
  expected : Int32,
  stages : Array[Json],
  proposal : Report,
) -> Report {
  let status = match code {
    0 => "verified"
    1 => "failed"
    _ => "unknown"
  }
  let detail = match index {
    Some(n) => " at S" + n.to_string()
    None => ""
  }
  {
    code,
    summary: "Offline transition history: " +
    status +
    detail +
    " (" +
    reason +
    ")\n",
    data: Json::object({
      "schema": Json::string("ros2-qos-history-audit/v1"),
      "tool_version": Json::string(version),
      "offline_only": @json.to_json(true),
      "status": Json::string(status),
      "reason": Json::string(reason),
      "exit_code": @json.to_json(code),
      "first_problem": index
      .map(fn(n) { @json.to_json(n) })
      .unwrap_or(Json::null()),
      "expected_stages": @json.to_json(expected),
      "audited_stages": @json.to_json(stages.length()),
      "stages": Json::array(stages),
      "coverage": history_coverage(stages),
      "transition": proposal.data,
    }),
  }
}

///|
fn history_units(doc : Map[String, Json]) -> Map[String, Json] raise InputError {
  let units = Map([])
  for row in list(field(doc, "units", "snapshot"), "units") {
    let id = required_text(object(row, "unit"), "id", "unit")
    units[id] = row
  }
  units
}

///|
/// The scope only names currently active endpoints. The static plan here
/// serves to apply the original requirements at S0 of each projected graph.
fn projected_audit(
  original : Map[String, Json],
  active : Map[String, Json],
  requirements : Json,
  objective : Json,
  observed : String,
  digest : String,
  stage : Int32,
  criteria : String,
  window : Json,
) -> Report raise InputError {
  let expected = original.copy()
  let names = active.keys().to_array()
  names.sort()
  expected["units"] = Json::array(names.map(fn(name) { active[name] }))
  let scope : Json = {
    "schema": "ros2-qos-plan/v1",
    "steps": @json.to_json(names),
    "objective": objective,
    "required": requirements,
  }
  audit_stage(
    Json::object(expected).stringify(),
    scope.stringify(),
    observed,
    stage,
    criteria,
    window.stringify(),
    digest,
  )
}

///|
/// The deployment inventory, not a self-reported GID, defines a relay's origin.
/// Require attribution even for a single reader with a minimum of one writer.
fn history_origins(
  window : Map[String, Json],
  allowed : Map[String, String],
) -> (Int32, String) raise InputError {
  for item in list(field(window, "routes", "window"), "routes") {
    let route = object(item, "route")
    guard route.get("sources") is Some(Array(sources)) else {
      return (2, "unattributed_delivery")
    }
    for source in sources {
      let row = object(source, "source")
      let unit = required_text(row, "unit", "source")
      guard optional_text(row, "origin", "source") is Some(origin) else {
        return (2, "missing_origin")
      }
      guard allowed.get(unit) is Some(identity) else {
        return (1, "inactive_writer")
      }
      if identity != origin {
        return (1, "unexpected_origin")
      }
    }
  }
  (0, "current")
}

///|
/// Recompute the minimum-cost recommendation and replay its complete history.
/// The caller supplies SHA-256 over the UTF-8 bytes of each raw snapshot string.
/// Only replace-based plans with optional temporary publishers are supported.
pub fn audit_history(
  old_text : String,
  new_text : String,
  plan_text : String,
  options_text : String,
  history_text : String,
  sha256 : (String) -> String,
) -> Report raise InputError {
  let proposal = transition(old_text, new_text, plan_text, options_text)
  let model = parse_plan(plan_text)
  guard !model.required.is_empty() else {
    fail("plan", "expected required subscriptions")
  }
  for step in model.actions {
    guard step.kind is Replace else {
      fail("plan", "history requires replace actions")
    }
  }
  let history = object(parse_document(history_text, "history"), "history")
  keys_allowed(history, ["schema", "criteria", "stages"], "history")
  check_schema(history, "ros2-qos-history/v1", "history")
  let criteria = field(history, "criteria", "history").stringify()
  let rows = list(field(history, "stages", "history"), "stages")
  guard rows.length() <= 137 else { fail("history", "too many stages") }
  let reports = []
  if proposal.code != 0 {
    return history_result(
      proposal.code,
      "no_verified_plan",
      None,
      0,
      reports,
      proposal,
    )
  }
  let steps = list(
    field(object(proposal.data, "transition"), "steps", "transition"),
    "steps",
  )
  let total = steps.length() + 1
  let old = object(parse_document(old_text, "old"), "old")
  let active = history_units(old)
  let target = history_units(object(parse_document(new_text, "new"), "new"))
  let inputs = object(parse_document(plan_text, "plan"), "plan")
  let requirements = field(inputs, "required", "plan")
  let objective = inputs.get("objective").unwrap_or(Json::string("strict"))
  let sources = object(parse_document(options_text, "options"), "options")
  let relay = Map([])
  let owners = Map([])
  for name, _ in active {
    owners[name] = name
  }
  for entry in list(field(sources, "sources", "options"), "sources") {
    let row = object(entry, "source")
    let name = required_text(row, "unit", "source")
    let publisher = field(row, "publisher", "source")
    let temporary : Json = {
      "id": Json::string(name),
      "endpoints": [publisher],
    }
    relay[name] = temporary
  }
  let mut last_end = -1.0
  for i in 0..<total {
    if i >= rows.length() {
      return history_result(
        2,
        "missing_stage",
        Some(i),
        total,
        reports,
        proposal,
      )
    }
    let row = object(rows[i], "stage")
    keys_allowed(row, ["action", "snapshot", "window"], "stage")
    let action = field(row, "action", "stage")
    let planned = if i == 0 { Json::null() } else { steps[i - 1] }
    if !action.equal(planned) {
      return history_result(
        1,
        "unexpected_action",
        Some(i),
        total,
        reports,
        proposal,
      )
    }
    if i > 0 {
      let event = object(planned, "action")
      let name = required_text(event, "unit", "action")
      match required_text(event, "kind", "action") {
        "activate" => {
          active[name] = relay[name]
          owners[name] = required_text(event, "origin", "action")
        }
        "withdraw" => {
          active.remove(name)
          owners.remove(name)
        }
        "replace" => active[name] = target[name]
        _ => fail("action", "unsupported transition action")
      }
    }
    guard field(row, "snapshot", "stage") is String(observed) &&
      observed.length() > 0 &&
      observed.length() <= 2097152 else {
      fail(
        "stage.snapshot", "expected captured JSON text up to 2097152 UTF-16 units",
      )
    }
    let doc = field(row, "window", "stage")
    let window = object(doc, "window")
    guard time_field(window, "start_ms") is Some(start) &&
      time_field(window, "end_ms") is Some(end) &&
      start >= last_end &&
      end > start else {
      return history_result(
        2,
        "invalid_chronology",
        Some(i),
        total,
        reports,
        proposal,
      )
    }
    last_end = end
    let digest = sha256(observed)
    guard window.get("observed_sha256") is Some(String(expected_hash)) &&
      digest == expected_hash &&
      digest.length() == 64 else {
      return history_result(
        2,
        "unbound_snapshot",
        Some(i),
        total,
        reports,
        proposal,
      )
    }
    let report = projected_audit(
      old, active, requirements, objective, observed, digest, i, criteria, doc,
    )
    let audited = object(report.data, "audit")
    audited["window_start_ms"] = @json.to_json(start)
    audited["window_end_ms"] = @json.to_json(end)
    reports.push(Json::object(audited))
    if report.code != 0 {
      return history_result(
        report.code,
        "stage_check",
        Some(i),
        total,
        reports,
        proposal,
      )
    }
    let (code, reason) = history_origins(window, owners)
    if code != 0 {
      return history_result(code, reason, Some(i), total, reports, proposal)
    }
  }
  if rows.length() != total {
    return history_result(
      1,
      "extra_stage",
      Some(total),
      total,
      reports,
      proposal,
    )
  }
  history_result(0, "all_stages_verified", None, total, reports, proposal)
}

///|
/// Summarize observed coverage separately from the unobserved intervals
/// between windows. No interpolation or continuity assumption across a gap.
fn history_coverage(reports : Array[Json]) -> Json {
  let mut previous = 0.0
  let mut span = 0.0
  let mut observed = 0.0
  let mut largest = 0.0
  for i, report in reports {
    guard lookup(report, "window_start_ms") is Number(start, ..) &&
      lookup(report, "window_end_ms") is Number(end, ..) else {
      continue
    }
    if i > 0 {
      let gap = start - previous
      span += gap
      if gap > largest {
        largest = gap
      }
    }
    observed += end - start
    previous = end
  }
  {
    "observed_ms": @json.to_json(observed),
    "between_windows_ms": @json.to_json(span),
    "largest_gap_ms": @json.to_json(largest),
  }
}

///|
fn history_summary_zh(report : Report) -> String {
  let rows = lookup(report.data, "audited_stages").stringify()
  let total = lookup(report.data, "expected_stages").stringify()
  let position = match lookup(report.data, "first_problem") {
    Number(n, ..) => "S" + n.to_int().to_string() + " "
    _ => ""
  }
  let outcome = match label_of(report.data, "reason") {
    "all_stages_verified" =>
      "每个观测窗口都符合方案，已核对最后阶段的发布端。"
    "no_verified_plan" =>
      "未得到已验证的可行方案，请先检查过渡约束和搜索预算。"
    "missing_stage" =>
      "缺少这一阶段的记录，不能确认升级已经完成。"
    "extra_stage" =>
      "计划完成后还有额外记录，请检查是否混入了另一轮升级。"
    "unexpected_action" =>
      "动作与建议顺序不一致，请核对操作对象和接替来源。"
    "invalid_chronology" =>
      "时间窗重叠、倒序或缺少边界，请核对采集时钟。"
    "unbound_snapshot" =>
      "快照与窗口摘要不符，请恢复采集时的原始 JSON 文本。"
    "unattributed_delivery" | "missing_origin" =>
      "缺少分来源交付记录，请保留发布端标识。"
    "unexpected_origin" | "inactive_writer" =>
      "消息来自计划外的发布端，请核对来源清单。"
    "stage_check" =>
      "通信图或交付检查未通过，请用 --json 查看最后一条阶段记录。"
    _ => "请用 --json 查看阶段记录。"
  }
  let verdict = match report.verdict() {
    Pass => "历史复验通过"
    Fail => "历史复验失败"
    Unknown => "历史证据不足"
  }
  let gap = lookup(lookup(report.data, "coverage"), "between_windows_ms").stringify()
  verdict +
  "。已检查 " +
  rows +
  "/" +
  total +
  " 个阶段。" +
  position +
  outcome +
  "\n已检查的窗口之间共有 " +
  gap +
  " ms 未观测。本报告仅供离线复验，不能授权现场放行。"
}
