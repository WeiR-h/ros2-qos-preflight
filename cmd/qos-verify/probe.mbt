///|
/// The adapter only performs file and process I/O. No imports from the library
/// under test: even a bad exit code or a report printed to stderr must fail.
extern "js" fn read_fixture(name : String) -> String =
  #| name => {
  #|   const fs = process.getBuiltinModule('node:fs');
  #|   const path = process.getBuiltinModule('node:path');
  #|   return fs.readFileSync(path.join(process.argv[3] || '.', name + '.json'), 'utf8');
  #| }

///|
extern "js" fn invoke(request : String) -> String =
  #| request => {
  #|   const fs = process.getBuiltinModule('node:fs');
  #|   const path = process.getBuiltinModule('node:path');
  #|   const crypto = process.getBuiltinModule('node:crypto');
  #|   const proc = process.getBuiltinModule('node:child_process');
  #|   const root = fs.mkdtempSync(path.join(process.getBuiltinModule('node:os').tmpdir(),'qos-'));
  #|   try {
  #|     const {op,docs,flags} = JSON.parse(request);
  #|     const cli = process.argv[2] || path.resolve('dist/qos-preflight.js');
  #|     const argv = [cli, op];
  #|     const hashes = {};
  #|     for(const [key,text] of Object.entries(docs)){
  #|       const file = path.join(root, '输入 ' + key + '.json');
  #|       fs.writeFileSync(file,text);
  #|       hashes[key] = crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex');
  #|       argv.push('--' + key, file);
  #|     }
  #|     const {status,stdout,stderr,error} = proc.spawnSync(process.execPath, argv.concat(flags),
  #|       {timeout:15000,encoding:'utf8',windowsHide:true,maxBuffer:16*1024*1024});
  #|     if(error) throw error;
  #|     return JSON.stringify({status,stdout,stderr,hashes});
  #|   } finally { fs.rmSync(root,{recursive:true,force:true,maxRetries:3}); }
  #| }

///|
fn parse_doc(value : String) -> Json {
  @json.parse(value, reject_duplicate_keys=true) catch {
    err => abort("expected a JSON document: " + err.to_string())
  }
}

///|
fn example(name : String) -> Json {
  parse_doc(read_fixture("examples/" + name))
}

///|
fn field(doc : Json, path : String) -> Json {
  let mut result = doc
  for part in path.split(".") {
    let key = part.to_owned()
    result = match result {
      Object(m) => m.get(key).unwrap_or_else(fn() { abort("missing " + path) })
      Array(a) => {
        let i = @string.parse_int(key) catch { _ => abort("bad index: " + key) }
        guard i >= 0 && i < a.length() else { abort("out of range: " + path) }
        a[i]
      }
      _ => abort("invalid field: " + path)
    }
  }
  result
}

///|
fn items(doc : Json, path : String) -> Array[Json] {
  guard field(doc, path) is Array(xs) else { abort("expected array " + path) }
  xs
}

///|
fn string_field(doc : Json, path : String) -> String {
  guard field(doc, path) is String(value) else {
    abort("expected string " + path)
  }
  value
}

///|
fn object_copy(doc : Json) -> Map[String, Json] {
  guard doc is Object(obj) else { abort("expected an object") }
  obj.copy()
}

///|
/// Update only a single branch. Parent documents are shared across scenarios.
fn put(doc : Json, path : String, value : Json) -> Json {
  let parts = path.split(".").to_array()
  fn update(node : Json, depth : Int32) -> Json {
    let key = parts[depth].to_owned()
    let last = depth + 1 == parts.length()
    match node {
      Object(m) => {
        let out = m.copy()
        out[key] = if last { value } else { update(m[key], depth + 1) }
        Json::object(out)
      }
      Array(a) => {
        let out = a.copy()
        let i = @string.parse_int(key) catch { _ => abort("bad index: " + key) }
        out[i] = if last { value } else { update(a[i], depth + 1) }
        Json::array(out)
      }
      _ => abort("invalid replacement " + path)
    }
  }
  update(doc, 0)
}

///|
fn omit(doc : Json, key : String) -> Json {
  let m = object_copy(doc)
  m.remove(key)
  Json::object(m)
}

///|
fn append(doc : Json, path : String, value : Json) -> Json {
  let xs = items(doc, path).copy()
  xs.push(value)
  put(doc, path, Json::array(xs))
}

///|
fn expect(doc : Json, path : String, expected : Json) -> Unit {
  let actual = field(doc, path)
  if !actual.equal(expected) {
    abort(
      path +
      ": expected " +
      expected.stringify() +
      ", got " +
      actual.stringify(),
    )
  }
}

///|
fn contains(text : String, needle : String) -> Unit {
  if !text.contains(needle) {
    abort("missing " + needle + " in " + text)
  }
}

///|
fn json_text(doc : Json) -> String {
  match doc {
    String(raw) => raw
    _ => doc.stringify()
  }
}

///|
fn call(
  old : Json,
  next : Json,
  plan : Json,
  code : Int32,
  op~ : String = "check",
  extra~ : Map[String, Json] = {},
  stage? : String,
  mode~ : String = "json",
) -> Json {
  let docs = {
    "old": json_text(old),
    "new": json_text(next),
    "plan": json_text(plan),
  }
  for key, value in extra {
    docs[key] = json_text(value)
  }
  let flags = []
  if stage is Some(s) {
    flags.push("--stage")
    flags.push(s)
  }
  if mode != "text" {
    flags.push("--" + mode)
  }
  let request : Json = {
    "op": Json::string(op),
    "docs": @json.to_json(docs),
    "flags": @json.to_json(flags),
  }
  let result = parse_doc(invoke(request.stringify()))
  let stdout = string_field(result, "stdout")
  let stderr = string_field(result, "stderr")
  if !field(result, "status").equal(@json.to_json(code)) {
    abort(
      op +
      " expected exit " +
      code.to_string() +
      ", got " +
      field(result, "status").stringify() +
      " " +
      stderr +
      stdout,
    )
  }
  if code == 64 {
    guard stdout == "" && stderr != "" else { abort("invalid error stream") }
    return Json::string(stderr)
  }
  guard stderr == "" else { abort(stderr) }
  if mode != "json" {
    return Json::string(stdout)
  }
  let report = parse_doc(stdout)
  let schema = match op {
    "check" => "report"
    "suggest" => "suggestion"
    "compare" => "comparison"
    "verify" => "verification"
    "gate" => "gate"
    "live" => "live-gate"
    "live-set" => "live-set"
    "recover" => "recovery-report"
    "transition" => "transition"
    "audit-stage" => "stage-audit"
    "audit-history" => "history-audit"
    _ => abort("unknown command " + op)
  }
  expect(report, "exit_code", @json.to_json(code))
  expect(report, "schema", Json::string("ros2-qos-" + schema + "/v1"))
  expect(report, "input_sha256", field(result, "hashes"))
  report
}

///|
fn rejected(
  old : Json,
  next : Json,
  plan : Json,
  message : String,
  op~ : String = "check",
  extra~ : Map[String, Json] = {},
  stage? : String,
) -> Unit {
  let result = call(old, next, plan, 64, op~, extra~, stage?)
  contains(json_text(result), message)
}

///|
fn missing_file() -> Unit {
  let request =
    #|{"op":"check","docs":{},"flags":["--old","nonexistent"]}
  let output = parse_doc(invoke(request))
  expect(output, "status", 64)
  expect(output, "stdout", "")
  guard string_field(output, "stderr") != "" else {
    abort("no input diagnostic")
  }
}
