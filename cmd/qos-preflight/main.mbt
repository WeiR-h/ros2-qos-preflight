///|
#external
priv type FileRead

///|
extern "js" fn read_file(path : String, max_mib : Int32) -> FileRead =
  #| (path, maxMiB) => {
  #|   const fs = process.getBuiltinModule('node:fs');
  #|   const limit = maxMiB * 1024 * 1024;
  #|   try {
  #|     const info = fs.statSync(path);
  #|     if (!info.isFile() || info.size > limit) return {error: "expected a regular file of at most " + maxMiB + " MiB"};
  #|     const fd = fs.openSync(path, 'r');
  #|     try {
  #|       const buffer = Buffer.alloc(info.size + 1);
  #|       let read = 0;
  #|       while (read < buffer.length) {
  #|         const n = fs.readSync(fd, buffer, read, buffer.length - read, null);
  #|         if (!n) break;
  #|         read += n;
  #|       }
  #|       if (read !== info.size) return {error: "file size changed during read"};
  #|       return {text: new TextDecoder('utf-8', {fatal: true}).decode(buffer.subarray(0, read))};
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
extern "js" fn finish(code : Int32) -> Unit =
  #| (code) => { process.exitCode = code; }

///|
extern "js" fn stderr(message : String) -> Unit =
  #| (message) => { process.stderr.write(message + "\n"); }

///|
let help : String = "ros2-qos-preflight " +
  @preflight.version +
  "\nUsage: node qos-preflight.js COMMAND --old OLD.json --new NEW.json --plan PLAN.json [--json]\nCommands: check, compare (--against ALTERNATIVE.json), suggest, verify (--observed STAGES.json).\nExit: 0 checked scope passes; 1 confirmed issue; 2 uncertain; 64 invalid input."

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
fn input(path : String, max_mib~ : Int32 = 2) -> String raise CliError {
  let file = read_file(path, max_mib)
  let error = file.error()
  if error != "" {
    raise CliError("cannot read " + path + ": " + error)
  }
  file.text()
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
    "compare" => ["--old", "--new", "--plan", "--against"]
    "verify" => ["--old", "--new", "--plan", "--observed"]
    _ =>
      raise CliError("expected check, compare, suggest or verify (see --help)")
  }
  let paths : Map[String, String] = Map([])
  let mut json = false
  let mut i = 1
  while i < args.length() {
    let arg = args[i]
    if arg == "--json" && !json {
      json = true
      i += 1
    } else if required.contains(arg) {
      if paths.contains(arg) ||
        i + 1 >= args.length() ||
        args[i + 1].has_prefix("--") {
        raise CliError("missing or duplicate argument for " + arg)
      }
      paths[arg] = args[i + 1]
      i += 2
    } else {
      raise CliError("unexpected or duplicate argument " + arg)
    }
  }
  for flag in required {
    if !paths.contains(flag) {
      raise CliError(command + " is missing " + flag)
    }
  }
  let old = input(paths["--old"])
  let new = input(paths["--new"])
  let plan = input(paths["--plan"])
  let report = match command {
    "compare" => @preflight.compare(old, new, plan, input(paths["--against"]))
    "suggest" => @preflight.suggest(old, new, plan)
    "verify" =>
      @preflight.verify(old, new, plan, input(paths["--observed"], max_mib=16))
    _ => @preflight.analyze(old, new, plan)
  }
  if json {
    println(report.data.stringify(indent=2))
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
