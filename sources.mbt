///|
fn[T] first_where(items : Array[T], predicate : (T) -> Bool) -> T? {
  items.search_by(predicate).map(fn(i) { items[i] })
}

///|
/// Sequence labels are scoped to the current writer instance and observation.
/// Origin is supplied by the trusted deployment inventory, not a DDS GID.
fn source_counts(
  rows : Array[Json],
  observed : Snapshot,
  need : Requirement,
  stage : Int32,
  start : Double,
  minimum : Int32,
  percent : Int32,
) -> (String, Int32, Int32, Array[Json]) raise InputError {
  let detail : Array[Json] = []
  guard rows.length() <= 512 else { fail("sources", "too many writers") }
  let origins : Map[String, Bool] = Map([])
  let units : Map[String, Bool] = Map([])
  let mut sent = 0
  let mut fresh = 0
  let mut passed = 0
  guard observed.units.get(need.unit) is Some(reader) &&
    first_where(reader, fn(e) { e.id == need.endpoint && !e.publisher })
    is Some(sub) else {
    return ("unbound_reader", 0, 0, detail)
  }
  for item in rows {
    let row = object(item, "sources")
    keys_allowed(
      row,
      ["unit", "endpoint", "origin", "gid", "epoch", "sent", "received"],
      "sources",
    )
    guard optional_text(row, "unit", "sources") is Some(unit) &&
      optional_text(row, "endpoint", "sources") is Some(endpoint) &&
      optional_text(row, "origin", "sources") is Some(origin) &&
      writer_gid(optional_text(row, "gid", "sources")) is Some(gid) &&
      time_field(row, "epoch") is Some(epoch) &&
      epoch > 0 &&
      (need.publisher_unit is None || need.publisher_unit == Some(unit)) &&
      observed.units.get(unit) is Some(writers) &&
      first_where(writers, fn(e) {
        e.publisher && e.id == endpoint && writer_gid(e.gid) == Some(gid)
      })
      is Some(writer) &&
      writer.topic == sub.topic else {
      return ("unbound_writer", sent, fresh, detail)
    }
    let issues = pair_issues(
      {
        unit,
        generation: "observed",
        source: observed.source,
        endpoint: writer,
      },
      {
        unit: need.unit,
        generation: "observed",
        source: observed.source,
        endpoint: sub,
      },
    )
    if pair_status(issues) != "matched" {
      return ("incompatible_source", sent, fresh, detail)
    }
    if origins.contains(origin) || units.contains(unit) {
      return ("duplicate_source", sent, fresh, detail)
    }
    origins[origin] = true
    units[unit] = true
    guard sequences(row, "sent") is Some(tx) &&
      sequences(row, "received") is Some(rx) else {
      return ("missing_sequences", sent, fresh, detail)
    }
    let prefix = "\{gid}@\{epoch.to_int64()}@\{stage}@\{start.to_int64()}@"
    for id, _ in tx {
      if !id.has_prefix(prefix) || id.length() <= prefix.length() {
        return ("stale_source", sent, fresh, detail)
      }
    }
    let mut count = 0
    for id, _ in rx {
      if tx.contains(id) {
        count += 1
      }
    }
    sent += tx.length()
    fresh += count
    if sent > 20000 {
      fail("sources", "at most 20000 messages per route")
    }
    let ok = count >= minimum && count * 100 >= tx.length() * percent
    if ok {
      passed += 1
    }
    detail.push(
      Json::object({
        "unit": Json::string(unit),
        "endpoint": Json::string(endpoint),
        "origin": Json::string(origin),
        "gid": Json::string(gid),
        "epoch": @json.to_json(epoch),
        "sent": @json.to_json(tx.length()),
        "received": @json.to_json(count),
        "pass": @json.to_json(ok),
      }),
    )
  }
  let reason = if passed >= need.min_publisher_units {
    "current"
  } else if rows.length() < need.min_publisher_units {
    "missing_sources"
  } else {
    "source_shortfall"
  }
  (reason, sent, fresh, detail)
}
