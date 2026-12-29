///|
/// Overall result of a completed operation. Invalid input raises InputError.
#derive(Eq)
pub(all) enum Verdict {
  Pass
  Fail
  Unknown
}

///|
/// One required subscription at the first affected stage of an analysis.
/// Sources are deployment units, never individual endpoints.
pub struct Impact {
  step : Int32
  unit : String
  endpoint : String
  status : String
  sources : Array[String]
  minimum : Int32
  reason : String
  publisher : String?
  policy : String?
  offered : String?
  requested : String?
}

///|
pub fn Report::verdict(self : Report) -> Verdict {
  match self.code {
    0 => Pass
    1 => Fail
    _ => Unknown
  }
}

///|
fn lookup(value : Json, key : String) -> Json {
  guard value is Object(fields) else { return @json.null }
  fields.get(key).unwrap_or(@json.null)
}

///|
fn value_text(value : Json) -> String? {
  if value is String(s) {
    Some(s)
  } else {
    None
  }
}

///|
fn value_number(value : Json) -> Int32? {
  if value is Number(n, ..) {
    Some(n.to_int())
  } else {
    None
  }
}

///|
fn value_list(value : Json) -> Array[Json] {
  if value is Array(items) {
    items
  } else {
    []
  }
}

///|
fn label_of(value : Json, key : String) -> String {
  value_text(lookup(value, key)).unwrap_or("")
}

///|
/// First known failure, or the first uncertain stage when there are no failures.
/// Only analysis reports have rollout stages.
pub fn Report::first_affected_step(self : Report) -> Int32? {
  let key = if self.code == 1 { "first_failure" } else { "first_unknown" }
  value_number(lookup(self.data, key))
}

///|
/// First stage below the requested number of independent publishing units.
pub fn Report::first_required_loss(self : Report) -> Int32? {
  value_number(lookup(self.data, "first_required_loss"))
}

///|
/// At the selected stage prefer an unavailable requirement over a single
/// broken route. Do not attribute an unrelated publisher to a scoped rule.
pub fn Report::first_impact(self : Report) -> Impact? {
  guard self.first_affected_step() is Some(index) else { return None }
  let stages = value_list(lookup(self.data, "steps"))
  guard index >= 0 && index < stages.length() else { return None }
  let stage = stages[index]
  let issues = value_list(lookup(stage, "issues"))
  let mut best = None
  let mut priority = 0
  for req in value_list(lookup(stage, "required")) {
    let unit = label_of(req, "unit")
    let endpoint = label_of(req, "endpoint")
    let scope = label_of(req, "publisher_unit")
    let status = label_of(req, "status")
    let mut cause = @json.null
    for issue in issues {
      let sub = lookup(issue, "subscription")
      let source = label_of(lookup(issue, "publisher"), "unit")
      if label_of(sub, "unit") != unit ||
        label_of(sub, "endpoint") != endpoint ||
        source == "" ||
        (scope != "" && source != scope) {
        continue
      }
      if label_of(issue, "severity") == "failure" {
        cause = issue
        break
      }
      if cause is Null &&
        (status != "matched" || label_of(issue, "severity") == "unknown") {
        cause = issue
      }
    }
    let weight = match status {
      "unavailable" => 4
      _ if label_of(cause, "severity") == "failure" => 3
      "unresolved" => 2
      _ if !(cause is Null) => 1
      _ => 0
    }
    if weight <= priority {
      continue
    }
    priority = weight
    let sources = value_list(lookup(req, "confirmed_publisher_units")).filter_map(fn(
        v,
      ) {
        value_text(v)
      },
    )
    let reason = if cause is Null {
      if status == "unresolved" {
        "required_unresolved"
      } else {
        "required_unavailable"
      }
    } else {
      label_of(cause, "code")
    }
    let impact : Impact = {
      step: index,
      unit,
      endpoint,
      status,
      sources,
      minimum: value_number(lookup(req, "min_publisher_units")).unwrap_or(1),
      reason,
      publisher: value_text(lookup(lookup(cause, "publisher"), "unit")),
      policy: value_text(lookup(cause, "policy")),
      offered: value_text(lookup(cause, "offered")),
      requested: value_text(lookup(cause, "requested")),
    }
    best = Some(impact)
  }
  best
}

///|
/// Concise Chinese analysis for operators. JSON and English output stay stable.
pub fn Report::summary_zh(self : Report) -> String {
  if label_of(self.data, "schema") == "ros2-qos-history-audit/v1" {
    return history_summary_zh(self)
  }
  if label_of(self.data, "schema") != "ros2-qos-report/v1" {
    return self.summary
  }
  let verdict = match self.verdict() {
    Pass => {
      if label_of(self.data, "objective") == "required" {
        if lookup(self.data, "first_qos_mismatch") is Number(i, ..) {
          return "必需订阅通过。S" +
            i.to_int().to_string() +
            " 存在单路冲突，详见 --json。"
        }
        return "通过。每个阶段的必需订阅均满足最低来源数。"
      }
      return "通过。所有稳定阶段均通过所选 QoS 与订阅检查。"
    }
    Fail => "检查失败"
    Unknown => "证据不足"
  }
  let step = self.first_affected_step().unwrap_or(0)
  let prefix = "\{verdict}。S\{step} "
  guard self.first_impact() is Some(impact) else {
    return prefix +
      "存在未关联到必需订阅的检查项，请查阅 --json。"
  }
  let detail = if impact.policy is Some(policy) {
    let offered = impact.offered.unwrap_or("未知")
    let requested = impact.requested.unwrap_or("未知")
    let source = impact.publisher.unwrap_or("发布端")
    let note = if impact.reason == "qos_incompatible" {
      "单路冲突"
    } else {
      "策略未确认"
    }
    "\{note}。按 \{policy}，\{source} 提供 \{offered}，订阅端要求 \{requested}。"
  } else if impact.reason == "type_mismatch" {
    "消息类型或类型哈希不同。"
  } else {
    ""
  }
  let state = match impact.status {
    "matched" => "订阅仍可用"
    "unavailable" =>
      if impact.sources.is_empty() {
        "没有匹配来源"
      } else {
        "独立来源不足"
      }
    _ => "尚不能确认订阅可用"
  }
  let later = match self.first_required_loss() {
    Some(loss) if loss > step =>
      "必需订阅首次低于要求发生在 S\{loss}。"
    _ => ""
  }
  prefix +
  "\{impact.unit}/\{impact.endpoint} " +
  detail +
  "\{state}，已确认 \{impact.sources.length()}/\{impact.minimum} 个独立发布单元。" +
  later
}
