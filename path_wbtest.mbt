///|
test "path segments inspect interior cells in either direction" {
  let g : Raster = { width: 5, height: 3, rows: [".....", "..#..", "....."], }
  let a = (0.5, 1.5)
  let b = (4.5, 1.5)
  assert_false(g.clear(a, b))
  assert_false(g.clear(b, a))
  assert_false(g.clear((2.0, 0.1), (2.0, 2.2)))
  assert_false(g.clear((2.0, 2.2), (2.0, 0.1)))
  assert_false(g.clear((2.5, 1.5), (2.5, 1.5)))
  assert_true(g.clear((0.0, 0.0), (4.9, 0.9)))
  assert_true(g.clear((0.5, 1.5), (0.5, 1.5)))
}

///|
test "do not cut through blocked corners on diagonal segments" {
  let g : Raster = { width: 2, height: 2, rows: [".#", ".."], }
  assert_false(g.clear((0.5, 0.5), (1.5, 1.5)))
  assert_false(g.clear((1.5, 1.5), (0.5, 0.5)))
  assert_true(g.clear((0.5, 0.5), (0.5, 1.5)))
  assert_true(g.clear((0.5, 1.5), (1.5, 1.5)))
}
