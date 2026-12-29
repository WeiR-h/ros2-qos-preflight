///|
#external
priv type FileRead

///|
extern "js" fn read_file(path : String, max_mib : Int32) -> FileRead =
  #| (path, maxMiB) => {
  #|   const fs = process.getBuiltinModule('node:fs');
  #|   const crypto = process.getBuiltinModule('node:crypto');
  #|   const limit = maxMiB * 1024 * 1024;
  #|   const sizeError = "expected a regular file of at most " + maxMiB + " MiB";
  #|   try {
  #|     if (!fs.statSync(path).isFile()) return {error: sizeError};
  #|     const fd = fs.openSync(path, fs.constants.O_RDONLY | (fs.constants.O_NONBLOCK ?? 0));
  #|     try {
  #|       const before = fs.fstatSync(fd, {bigint: true});
  #|       if (!before.isFile() || before.size > BigInt(limit)) return {error: sizeError};
  #|       const buffer = Buffer.alloc(Number(before.size) + 1);
  #|       let read = 0;
  #|       while (read < buffer.length) {
  #|         const n = fs.readSync(fd, buffer, read, buffer.length - read, null);
  #|         if (!n) break;
  #|         read += n;
  #|       }
  #|       const after = fs.fstatSync(fd, {bigint: true});
  #|       if (BigInt(read) !== before.size || after.size !== before.size ||
  #|           after.mtimeNs !== before.mtimeNs || after.ctimeNs !== before.ctimeNs) {
  #|         return {error: "file changed during read"};
  #|       }
  #|       const bytes = buffer.subarray(0, read);
  #|       return {text: new TextDecoder('utf-8', {fatal: true}).decode(bytes),
  #|               hash: crypto.createHash('sha256').update(bytes).digest('hex')};
  #|     } finally { fs.closeSync(fd); }
  #|   } catch (err) {
  #|     return {error: err.code || err.message};
  #|   }
  #| }

///|
extern "js" fn FileRead::error(self : FileRead) -> String =
  #| (r) => r.error ?? ""

///|
extern "js" fn FileRead::text(self : FileRead) -> String =
  #| (r) => r.text ?? ""

///|
extern "js" fn FileRead::hash(self : FileRead) -> String =
  #| (r) => r.hash

///|
extern "js" fn finish(code : Int32) -> Unit =
  #| (code) => { process.exitCode = code; }

///|
extern "js" fn stderr(message : String) -> Unit =
  #| (message) => { process.stderr.write(message + "\n"); }

///|
extern "js" fn hash_snapshot(snapshot : String) -> String =
  #| value => process.getBuiltinModule('node:crypto').createHash('sha256').update(value, 'utf8').digest('hex')

///|
extern "js" fn now_ms() -> Double =
  #| () => Date.now()

///|
let help : String = "ros2-qos-preflight " +
  @preflight.version +
  "\nUsage: node qos-preflight.js COMMAND --old OLD.json --new NEW.json --plan PLAN.json [--json] (check and audit-history also accept --zh)\nCommands: check, compare (--against ALTERNATIVE.json), suggest, transition (--options ALLOWED.json), audit-history (--options ALLOWED.json --history STAGES.json, offline only), verify (--observed STAGES.json), gate (--stage N --observed SNAPSHOT.json), live, live-set, audit-stage (offline only) or recover (gate flags plus --criteria RULES.json --window DELIVERY.json).\nExit: 0 checked scope passes; 1 confirmed issue; 2 uncertain; 64 invalid input."

///|
suberror CliError {
  CliError(String)
}

///|
impl Show for CliError with fn output(self, logger) {
  let CliError(message) = self
  logger.write_string(message)
}

///|
fn input(path : String, max_mib : Int32) -> FileRead raise CliError {
  let file = read_file(path, max_mib)
  let error = file.error()
  if error != "" {
    raise CliError("cannot read " + path + ": " + error)
  }
  file
}

///|
fn run(args : ArrayView[String]) -> Int32 raise {
  if args.length() == 1 && (args[0] == "--help" || args[0] == "-h") {
    println(help)
    return 0
  }
  if args.length() == 1 && args[0] == "--version" {
    println("ros2-qos-preflight " + @preflight.version)
    return 0
  }
  let command = if args.is_empty() { "" } else { args[0] }
  let required = match command {
    "check" | "suggest" => ["--old", "--new", "--plan"]
    "audit-history" => ["--old", "--new", "--plan", "--options", "--history"]
    "transition" => ["--old", "--new", "--plan", "--options"]
    "compare" => ["--old", "--new", "--plan", "--against"]
    "verify" => ["--old", "--new", "--plan", "--observed"]
    "live" | "live-set" | "audit-stage" | "recover" =>
      [
        "--old", "--new", "--plan", "--observed", "--stage", "--criteria", "--window",
      ]
    "gate" => ["--old", "--new", "--plan", "--observed", "--stage"]
    _ =>
      raise CliError(
        "expected check, compare, suggest, transition (--options ALLOWED.json), audit-history (--options ALLOWED.json --history STAGES.json, offline only), verify, gate, live, live-set, audit-stage (offline only) or recover (see --help)",
      )
  }
  let options : Map[String, String] = Map([])
  let mut json = false
  let mut chinese = false
  let mut i = 1
  while i < args.length() {
    let arg = args[i]
    if arg == "--zh" &&
      (command == "check" || command == "audit-history") &&
      !json &&
      !chinese {
      chinese = true
      i += 1
    } else if arg == "--json" && !json && !chinese {
      json = true
      i += 1
    } else if required.contains(arg) {
      if options.contains(arg) ||
        i + 1 >= args.length() ||
        args[i + 1].has_prefix("--") {
        raise CliError("missing or duplicate argument for " + arg)
      }
      options[arg] = args[i + 1]
      i += 2
    } else {
      raise CliError("unexpected or duplicate argument " + arg)
    }
  }
  let files : Map[String, FileRead] = Map([])
  let hashes : Map[String, Json] = Map([])
  for flag in required {
    if !options.contains(flag) {
      raise CliError(command + " is missing " + flag)
    }
  }
  for flag in required {
    if flag == "--stage" {
      continue
    }
    let limit = if (command == "verify" && flag == "--observed") ||
      flag == "--history" {
      16
    } else {
      2
    }
    let file = input(options[flag], limit)
    files[flag] = file
    hashes[flag[2:].to_owned()] = Json::string(file.hash())
  }
  let old = files["--old"].text()
  let new = files["--new"].text()
  let plan = files["--plan"].text()
  let report = match command {
    "compare" => @preflight.compare(old, new, plan, files["--against"].text())
    "audit-history" =>
      @preflight.audit_history(
        old,
        new,
        plan,
        files["--options"].text(),
        files["--history"].text(),
        hash_snapshot,
      )
    "transition" =>
      @preflight.transition(old, new, plan, files["--options"].text())
    "suggest" => @preflight.suggest(old, new, plan)
    "verify" => @preflight.verify(old, new, plan, files["--observed"].text())
    "gate" | "live" | "live-set" | "audit-stage" | "recover" => {
      let value = options["--stage"]
      let stage = @string.parse_int(value[:]) catch {
        _ => raise CliError("--stage must be a non-negative integer")
      }
      guard stage >= 0 && value == stage.to_string() else {
        raise CliError("--stage must be a non-negative integer")
      }
      if command == "audit-stage" {
        guard old == new else {
          raise CliError(
            "audit-stage needs the same projected snapshot for old and new",
          )
        }
        @preflight.audit_stage(
          old,
          plan,
          files["--observed"].text(),
          stage,
          files["--criteria"].text(),
          files["--window"].text(),
          files["--observed"].hash(),
        )
      } else if command != "gate" {
        let evaluate = match command {
          "live" => @preflight.live_gate
          "recover" => @preflight.recover
          _ => @preflight.live_set
        }
        evaluate(
          old,
          new,
          plan,
          files["--observed"].text(),
          stage,
          files["--criteria"].text(),
          files["--window"].text(),
          files["--observed"].hash(),
          now_ms(),
        )
      } else {
        @preflight.gate(old, new, plan, files["--observed"].text(), stage)
      }
    }
    _ => @preflight.analyze(old, new, plan)
  }
  if json {
    if report.data is Object(fields) {
      fields["input_sha256"] = Json::object(hashes)
    }
    println(report.data.stringify(indent=2))
  } else if chinese {
    println(report.summary_zh())
  } else {
    println(report.summary)
  }
  report.code
}

///|
fn main {
  let code = run(@env.args()[2:]) catch {
    @preflight.Invalid(message) | CliError(message) => {
      stderr("ros2-qos-preflight: " + message)
      64
    }
    error => {
      stderr("ros2-qos-preflight: " + error.to_string())
      64
    }
  }
  finish(code)
}
