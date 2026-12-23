"""Collect state-N.json snapshots into one immutable observation input for verify."""
import argparse
import json
from pathlib import Path
import re

def bundle(observations):
    return {"schema": "ros2-qos-observations/v1",
            "stages": [{"index": i, "snapshot": doc} for i, doc in enumerate(observations)]}

def read_observations(directory):
    files = {}
    for entry in directory.glob("state-*.json"):
        match = re.fullmatch(r"state-(0|[1-9][0-9]*)\.json", entry.name)
        if not match:
            raise ValueError(f"invalid stage filename: {entry.name}")
        files[int(match.group(1))] = entry
    if not files or len(files) > 257 or sorted(files) != list(range(len(files))):
        raise ValueError("expected contiguous state-N.json files starting at state-0.json")
    output = []
    for i in range(len(files)):
        doc = json.loads(files[i].read_text(encoding="utf-8"))
        if doc.get("schema") not in ("ros2-qos-snapshot/v1", "ros2-qos-snapshot/v2"):
            raise ValueError(f"invalid snapshot schema: {files[i].name}")
        output.append(doc)
    return output

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stages", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    options = parser.parse_args()
    try:
        observation = bundle(read_observations(options.stages))
        with options.out.open("x", encoding="utf-8") as output:
            json.dump(observation, output, indent=2, ensure_ascii=False)
            output.write("\n")
    except (OSError, ValueError) as error:
        parser.exit(2, f"could not assemble observations: {error}\n")

if __name__ == "__main__":
    main()
