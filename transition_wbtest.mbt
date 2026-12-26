///|
test "extra operations precede peak and cumulative residence" {
  let continuous : Cost = { extra: 4, peak: 2, residence: 12, }
  let split : Cost = { extra: 6, peak: 1, residence: 9, }
  let compact : Cost = { extra: 4, peak: 1, residence: 8, }
  assert_true(continuous.less(split))
  assert_true(compact.less(continuous))
  assert_false(continuous.less(compact))
  let later : Cost = { ..compact, residence: 9, }
  assert_true(compact.less(later))
  assert_false(compact.less(compact))
}

///|
test "all cost dimensions are bounded below by their current prefix" {
  let origin : Cost = { extra: 0, peak: 0, residence: 0, }
  for n in 1..<5 {
    let paid : Cost = { extra: 2 * n, peak: n, residence: n, }
    assert_true(origin.less(paid))
    let extra : Cost = { ..paid, extra: paid.extra + 2, }
    let longer : Cost = { ..paid, residence: paid.residence + 1, }
    assert_true(paid.less(extra))
    assert_true(paid.less(longer))
    assert_false(longer.less(paid))
  }
}
