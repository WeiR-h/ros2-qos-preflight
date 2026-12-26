///|
/// Coordinates are in grid cells with origin at the lower left, y increasing up.
priv struct Raster {
  width : Int32
  height : Int32
  rows : Array[String]
}

///|
fn raster(value : Json) -> Raster raise InputError {
  let rows = list(value, "path.grid")
  guard rows.length() > 0 && rows.length() <= 256 else {
    fail("path.grid", "expected 1..256 rows")
  }
  let data : Array[String] = []
  for row in rows {
    let s = nonempty(row, "path.grid")
    if s.length() > 256 || (!data.is_empty() && data[0].length() != s.length()) {
      fail("path.grid", "inconsistent grid width")
    }
    for i in 0..<s.length() {
      if s[i] != 35 && s[i] != 46 {
        fail("path.grid", "expected # or .")
      }
    }
    data.push(s)
  }
  { width: data[0].length(), height: data.length(), rows: data, }
}

///|
fn Raster::point(
  self : Raster,
  value : Json,
) -> (Double, Double) raise InputError {
  guard value is Array([Number(x, ..), Number(y, ..)]) &&
    x >= 0.0 &&
    y >= 0.0 &&
    x < self.width.to_double() &&
    y < self.height.to_double() else {
    fail("path.point", "expected [x,y] inside grid")
  }
  (x, y)
}

///|
/// Traverse every crossed grid cell; a corner touch also checks both neighbours.
fn Raster::clear(
  self : Raster,
  a : (Double, Double),
  b : (Double, Double),
) -> Bool {
  let mut x = a.0.to_int()
  let mut y = a.1.to_int()
  let last_x = b.0.to_int()
  let last_y = b.1.to_int()
  let sx = if a.0 < b.0 { 1 } else { -1 }
  let sy = if a.1 < b.1 { 1 } else { -1 }
  let dx = (b.0 - a.0) * sx.to_double()
  let dy = (b.1 - a.1) * sy.to_double()
  while true {
    if self.rows[y][x] == 35 {
      return false
    }
    if x == last_x && y == last_y {
      return true
    }
    let edge_x = if sx > 0 { x + 1 } else { x }
    let edge_y = if sy > 0 { y + 1 } else { y }
    let tx = (edge_x.to_double() - a.0) * sx.to_double() * dy
    let ty = (edge_y.to_double() - a.1) * sy.to_double() * dx
    if x == last_x {
      y += sy
    } else if y == last_y {
      x += sx
    } else if tx == ty {
      if self.rows[y][x + sx] == 35 || self.rows[y + sy][x] == 35 {
        return false
      }
      x += sx
      y += sy
    } else if tx < ty {
      x += sx
    } else {
      y += sy
    }
  }
  false
}

///|
fn same_cell(a : (Double, Double), b : (Double, Double)) -> Bool {
  a.0.to_int() == b.0.to_int() && a.1.to_int() == b.1.to_int()
}

///|
fn path_check(
  config : Json,
  update : Json?,
  delivery : Int32,
  window : Map[String, Json],
) -> (Int32, String) raise InputError {
  let policy = object(config, "path")
  keys_allowed(policy, ["grid", "start", "goal", "require_start"], "path")
  let g = raster(field(policy, "grid", "path"))
  let start = g.point(field(policy, "start", "path"))
  let goal = g.point(field(policy, "goal", "path"))
  guard delivery == 0 && update is Some(Object(u)) else {
    return (2, "delivery_unconfirmed")
  }
  guard u.get("planning") is Some(Object(p)) else { return (2, "missing_plan") }
  keys_allowed(
    p,
    ["request", "grid", "result", "points", "completed_ms", "started_ms"],
    "planning",
  )
  guard p.get("request") == u.get("request") &&
    time_field(p, "completed_ms") is Some(done) &&
    time_field(u, "received_ms") is Some(received) &&
    done >= received &&
    time_field(window, "end_ms") is Some(last) &&
    done <= last else {
    return (2, "unbound_plan")
  }
  let strict_start = match policy.get("require_start") {
    None => false
    Some(True) => true
    Some(False) => false
    _ => fail("require_start", "expected a boolean")
  }
  if strict_start || p.contains("started_ms") {
    guard time_field(p, "started_ms") is Some(begin) &&
      received < begin &&
      begin <= done else {
      return (2, "unbound_start")
    }
  }
  guard p.get("grid") is Some(grid) else { return (2, "missing_costmap") }
  if raster(grid).rows != g.rows {
    return (1, "stale_costmap")
  }
  guard p.get("points") is Some(Array(points)) else {
    return (2, "missing_points")
  }
  if p.get("result") is Some(String("no_path")) && points.is_empty() {
    return (1, "no_path")
  }
  guard p.get("result") is Some(String("success")) && !points.is_empty() else {
    return (2, "no_result")
  }
  if points.length() > 8192 {
    fail("planning", "over 8192 points")
  }
  let mut prev = g.point(points[0])
  if !same_cell(start, prev) {
    return (1, "wrong_start")
  }
  for pt in points {
    let next = g.point(pt)
    if !g.clear(prev, next) {
      return (1, "blocked_segment")
    }
    prev = next
  }
  if !same_cell(goal, prev) {
    return (1, "wrong_goal")
  }
  (0, "clear")
}

///|
fn merge_path(
  delivery : Report,
  status : Int32,
  detail : String,
) -> Report raise InputError {
  let fields = object(delivery.data, "report")
  let code = if delivery.code != 0 { delivery.code } else { status }
  fields["path_status"] = Json::string(verdict(status))
  fields["path_reason"] = Json::string(detail)
  fields["status"] = Json::string(verdict(code))
  fields["exit_code"] = @json.to_json(code)
  {
    code,
    data: Json::object(fields),
    summary: delivery.summary + "Path: \{detail}\n",
  }
}
