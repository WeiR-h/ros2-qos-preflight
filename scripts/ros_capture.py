"""Capture a named scope from a running ROS 2 Jazzy/Fast DDS graph."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import time



class CaptureError(ValueError):
    pass

def write_new(path, document):
    with Path(path).open("x", encoding="utf-8") as stream:
        json.dump(document, stream, ensure_ascii=False, indent=2)
        stream.write("\n")

def environment(node, config_id):
    from rclpy.utilities import get_rmw_implementation_identifier
    distro = os.environ.get("ROS_DISTRO")
    rmw = get_rmw_implementation_identifier()
    if distro != "jazzy" or rmw != "rmw_fastrtps_cpp":
        raise CaptureError(f"activate Jazzy/Fast DDS; got {distro!r}, {rmw!r}")
    return {"distro": distro, "rmw": rmw, "domain_id": node.context.get_domain_id(),
            "config_id": config_id}

def node_name(info):
    return info.node_namespace.rstrip("/") + "/" + info.node_name

def discovered(node, topic, direction, deadlines=False):
    getter = (node.get_publishers_info_by_topic if direction == "publisher"
              else node.get_subscriptions_info_by_topic)
    rows = []
    for info in getter(topic):
        value = info.topic_type_hash
        rows.append({
            "node": node_name(info), "topic": topic, "direction": direction,
            "message_type": info.topic_type,
            "type_hash": str(value) if value.version == 1 and any(value.value) else None,
            "gid": bytes(info.endpoint_gid).hex(),
            "reliability": info.qos_profile.reliability.name,
            "durability": info.qos_profile.durability.name,
        })
        if deadlines:
            ns = info.qos_profile.deadline.nanoseconds
            rows[-1]["deadline_ns"] = ("default" if ns in (0, 9223372036854775807)
                                        else str(ns) if 0 < ns < 9223372036854775807 else "unknown")
    return rows

def selectors(manifest):
    if manifest.get("schema") not in ("ros2-qos-capture/v1", "ros2-qos-capture/v2"):
        raise CaptureError("expected capture manifest v1 or v2")
    units = manifest["units"]
    if not units or len({unit["id"] for unit in units}) != len(units):
        raise CaptureError("capture units must be nonempty with unique IDs")
    for unit in units:
        rows = unit["endpoints"]
        if len({row["id"] for row in rows}) != len(rows):
            raise CaptureError(f'duplicate endpoint ID in {unit["id"]}')
        for row in rows:
            if row["direction"] not in {"publisher", "subscription"}:
                raise CaptureError("direction must be publisher or subscription")
            if not row["topic"].startswith("/") or not row["node"].startswith("/"):
                raise CaptureError("topic and node must be ROS fully qualified names")
    return units

def sample(node, units, allow_partial, previous_gids, deadlines=False):
    topics = sorted({row["topic"] for unit in units for row in unit["endpoints"]})
    graph = {(topic, direction): discovered(node, topic, direction, deadlines) for topic in topics
             for direction in ("publisher", "subscription")}
    selected = []
    matched_keys = set()
    for unit in units:
        active = []
        for entry in unit["endpoints"]:
            key = (entry["topic"], entry["direction"])
            candidates = [row for row in graph[key]
                          if row["node"] == entry["node"] and row["message_type"] == entry["message_type"]
                          and ("gid" not in entry or row["gid"] == entry["gid"])]
            if len(candidates) != 1:
                raise CaptureError(f'expected one endpoint for {unit["id"]}/{entry["id"]}; found {len(candidates)}')
            row = candidates[0]
            if row["gid"] == previous_gids.get((unit["id"], entry["id"])):
                raise CaptureError(f'still observing the old endpoint for {unit["id"]}/{entry["id"]}')
            identity = (*key, row["gid"])
            if identity in matched_keys:
                raise CaptureError(f'endpoint selected more than once: {row["gid"]}')
            matched_keys.add(identity)
            active.append({"id": entry["id"], **row})
        selected.append({"id": unit["id"], "endpoints": active})
    extras = sorted((topic, direction, row["node"], row["gid"])
                    for (topic, direction), rows in graph.items() for row in rows
                    if (topic, direction, row["gid"]) not in matched_keys)
    if extras and not allow_partial:
        raise CaptureError(f"unmapped peers on scoped topics: {extras}")
    return selected, extras

def capture_stamp(batch):
    if batch is not None and (not isinstance(batch, str) or not batch.strip() or batch != batch.strip()):
        raise CaptureError("batch must be a nonempty identifier without surrounding whitespace")
    ms = time.time_ns() // 1_000_000
    stamp = {"captured_at": datetime.fromtimestamp(ms / 1000, timezone.utc).isoformat(),
             "captured_ms": ms}
    if batch is not None:
        stamp["batch"] = batch
    return stamp


def capture(node, manifest, config_id, source, *, timeout=20.0, allow_partial=False,
            previous_gids=None, batch=None):
    import rclpy
    units = selectors(manifest)
    deadlines = manifest["schema"] == "ros2-qos-capture/v2"
    runtime_env = environment(node, config_id)
    deadline = time.monotonic() + timeout
    last = None
    stable = 0
    diagnostic = "graph changed"
    while time.monotonic() < deadline:
        rclpy.spin_once(node, timeout_sec=0.25)
        try:
            current = sample(node, units, allow_partial, previous_gids or {}, deadlines)
        except CaptureError as error:
            last, stable, diagnostic = None, 0, str(error)
            continue
        stable = stable + 1 if current == last else 1
        last = current
        if stable >= 3:
            selected, extras = current
            return {
                "schema": "ros2-qos-snapshot/v2" if deadlines else "ros2-qos-snapshot/v1", "source": source, "complete": not extras,
                "environment": runtime_env, "units": selected,
                **capture_stamp(batch), "unmapped_peers": extras,
            }
    raise CaptureError(f"could not capture a stable graph within {timeout:g}s: {diagnostic}")

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--config-id", required=True)
    parser.add_argument("--source", required=True)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--batch", help="unique ID shared with live criteria and delivery windows")
    parser.add_argument("--timeout", default=20.0, type=float)
    parser.add_argument("--allow-partial", action="store_true")
    flags = parser.parse_args()
    try:
        manifest = json.loads(flags.manifest.read_text(encoding="utf-8"))
        import rclpy
        rclpy.init(args=[])
        node = rclpy.create_node(f"qos_preflight_capture_{os.getpid()}", enable_rosout=False)
        try:
            data = capture(node, manifest, flags.config_id, flags.source, timeout=flags.timeout,
                           allow_partial=flags.allow_partial, batch=flags.batch)
            write_new(flags.out, data)
        finally:
            node.destroy_node()
            rclpy.try_shutdown()
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(2, f"capture failed: {error}\n")

if __name__ == "__main__":
    main()
