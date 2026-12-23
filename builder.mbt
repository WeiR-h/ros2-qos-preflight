///|
/// A captured ROS endpoint. Missing policies and hashes remain unresolved.
pub(all) struct Port {
  id : String
  node : String
  direction : Direction
  topic : String
  message_type : String
  type_hash : String?
  gid : String?
  reliability : Reliability?
  durability : Durability?
  deadline : Deadline?
}

///|
pub(all) enum Direction {
  Publisher
  Subscription
}

///|
pub(all) enum Reliability {
  BestEffort
  Reliable
}

///|
pub(all) enum Durability {
  Volatile
  TransientLocal
}

///|
pub(all) enum Deadline {
  Default
  Nanoseconds(Int64)
}

///|
pub(all) enum Change {
  ReplaceUnit(String)
  StopUnit(String)
  StartUnit(String)
}

///|
pub(all) struct Need {
  unit : String
  endpoint : String
  minimum : Int32
  publisher : String?
}

///|
fn Port::document(self : Port, deadlines : Bool) -> Json raise InputError {
  let fields = {
    "id": @json.to_json(self.id),
    "node": @json.to_json(self.node),
    "direction": @json.to_json(
      if self.direction is Publisher {
        "publisher"
      } else {
        "subscription"
      },
    ),
    "topic": @json.to_json(self.topic),
    "message_type": @json.to_json(self.message_type),
    "type_hash": nullable(self.type_hash),
    "gid": nullable(self.gid),
    "reliability": nullable(
      self.reliability.map(fn(r) {
        if r is Reliable {
          "RELIABLE"
        } else {
          "BEST_EFFORT"
        }
      }),
    ),
    "durability": nullable(
      self.durability.map(fn(d) {
        if d is Volatile {
          "VOLATILE"
        } else {
          "TRANSIENT_LOCAL"
        }
      }),
    ),
  }
  if deadlines {
    fields["deadline_ns"] = nullable(
      self.deadline.map(fn(value) {
        match value {
          Default => "default"
          Nanoseconds(ns) => ns.to_string()
        }
      }),
    )
  } else if self.deadline is Some(_) {
    fail("endpoint." + self.id, "enable deadlines to include a deadline")
  }
  Json::object(fields)
}

///|
/// Build a validated snapshot for the supported Jazzy / Fast DDS environment.
pub fn snapshot(
  source : String,
  domain_id : Int32,
  config_id : String,
  units : Array[(String, Array[Port])],
  complete~ : Bool,
  deadlines~ : Bool = false,
) -> String raise InputError {
  let rows = []
  for pair in units {
    let (id, endpoints) = pair
    let ports = []
    for endpoint in endpoints {
      ports.push(endpoint.document(deadlines))
    }
    rows.push(
      Json::object({ "id": @json.to_json(id), "endpoints": Json::array(ports) }),
    )
  }
  let doc = Json::object({
    "schema": @json.to_json(
      if deadlines {
        "ros2-qos-snapshot/v2"
      } else {
        "ros2-qos-snapshot/v1"
      },
    ),
    "source": @json.to_json(source),
    "environment": environment_json({
      distro: "jazzy",
      rmw: "rmw_fastrtps_cpp",
      domain_id,
      config_id,
    }),
    "complete": @json.to_json(complete),
    "units": Json::array(rows),
  })
  ignore(decode_snapshot(doc, "snapshot"))
  doc.stringify()
}

///|
/// Build a plan. Analysis checks lifecycle, references and precedence against both snapshots.
pub fn rollout(
  steps : Array[Change],
  required : Array[Need],
  precedence~ : Array[(String, String)] = [],
  required_only~ : Bool = false,
) -> String raise InputError {
  let actions = steps.map(fn(change) {
    let action : Action = match change {
      ReplaceUnit(unit) => { kind: Replace, unit, }
      StopUnit(unit) => { kind: Stop, unit, }
      StartUnit(unit) => { kind: Start, unit, }
    }
    action.view()
  })
  let rules = precedence.map(fn(pair) {
    let (a, b) = pair
    Json::object({ "before": @json.to_json(a), "after": @json.to_json(b) })
  })
  let needs = required.map(fn(n) {
    requirement_json({
      unit: n.unit,
      endpoint: n.endpoint,
      publisher_unit: n.publisher,
      min_publisher_units: n.minimum,
    })
  })
  let text = Json::object({
    "schema": @json.to_json("ros2-qos-plan/v2"),
    "steps": Json::array(actions),
    "objective": @json.to_json(
      if required_only {
        "required"
      } else {
        "strict"
      },
    ),
    "required": Json::array(needs),
    "precedence": Json::array(rules),
  }).stringify()
  ignore(parse_plan(text))
  text
}
