"""Real Jazzy Nav2 planner experiment, with fixed start and no robot hardware."""
import json
from pathlib import Path
import subprocess
import sys
import time

import rclpy
from rclpy.action import ActionClient
from lifecycle_msgs.srv import ChangeState
from nav2_msgs.action import ComputePathToPose
from nav2_msgs.srv import GetCostmap, LoadMap
from nav_msgs.msg import OccupancyGrid
from geometry_msgs.msg import PoseStamped
from rclpy.qos import QoSProfile, DurabilityPolicy

PARAMS = """
planner_server:
  ros__parameters:
    planner_plugins: ["GridBased"]
    GridBased:
      plugin: "nav2_navfn_planner::NavfnPlanner"
      tolerance: 0.05
      allow_unknown: false
      use_astar: true
global_costmap:
  global_costmap:
    ros__parameters:
      global_frame: map
      robot_base_frame: base_link
      update_frequency: 20.0
      publish_frequency: 5.0
      resolution: 0.1
      robot_radius: 0.22
      track_unknown_space: true
      plugins: ["static_layer", "inflation_layer"]
      inflation_layer:
        plugin: "nav2_costmap_2d::InflationLayer"
        inflation_radius: 0.38
        cost_scaling_factor: 5.0
      static_layer:
        plugin: "nav2_costmap_2d::StaticLayer"
        map_subscribe_transient_local: true
        map_topic: /map
"""
W, H = 80, 60
START, GOAL = [10, 20], [69, 20]


def grid(label):
    return ["".join("#" if x in (0,W-1) or y in (0,H-1) or (
        38 <= x <= 41 and (label == "C" or label == "B" and y < 40))
        else "." for x in range(W)) for y in range(H)]


def setup():
    Path("params.yaml").write_text(PARAMS)
    for label in "ABC":
        pixels = bytes(0 if c == "#" else 254 for row in reversed(grid(label)) for c in row)
        Path(label+".pgm").write_bytes(f"P5\n{W} {H}\n255\n".encode()+pixels)
        Path(label+".yaml").write_text(f"image: {label}.pgm\nmode: trinary\nresolution: 0.1\n"
            "origin: [0.0, 0.0, 0.0]\nnegate: 0\noccupied_thresh: 0.65\nfree_thresh: 0.25\n")


def wait(node, future, timeout=10):
    rclpy.spin_until_future_complete(node, future, timeout_sec=timeout)
    if not future.done():
        raise TimeoutError("Nav2 response")
    return future.result()


def client(node, kind, name):
    c = node.create_client(kind, name)
    if not c.wait_for_service(timeout_sec=12):
        raise TimeoutError(name)
    return c


def activate(node, name):
    c = client(node, ChangeState, f"/{name}/change_state")
    for transition in (1, 3):
        req = ChangeState.Request()
        req.transition.id = transition
        if not wait(node, c.call_async(req), 20).success:
            raise RuntimeError(f"{name} lifecycle {transition}")


def pose(xy):
    p = PoseStamped()
    p.header.frame_id = "map"
    p.pose.position.x, p.pose.position.y = [(v+0.5)/10 for v in xy]
    p.pose.orientation.w = 1.0
    return p


def run(record):
    setup()
    processes = []
    def start(pkg, exe, *args):
        processes.append(subprocess.Popen([f"/opt/ros/jazzy/lib/{pkg}/{exe}", *args]))
    rclpy.init()
    node = rclpy.create_node("preflight_observer")
    try:
        start("tf2_ros", "static_transform_publisher", "--x", "1.05", "--y", "2.05",
              "--frame-id", "map", "--child-frame-id", "base_link")
        start("nav2_map_server", "map_server", "--ros-args", "-p",
              "yaml_filename:="+str(Path("A.yaml").resolve()))
        start("nav2_planner", "planner_server", "--ros-args", "--params-file", "params.yaml")
        maps = []
        node.create_subscription(OccupancyGrid, "/map", maps.append,
                                 QoSProfile(depth=10, durability=DurabilityPolicy.TRANSIENT_LOCAL))
        activate(node, "map_server")
        activate(node, "planner_server")
        loader = client(node, LoadMap, "/map_server/load_map")
        costs = client(node, GetCostmap, "/global_costmap/get_costmap")
        action = ActionClient(node, ComputePathToPose, "/compute_path_to_pose")
        if not action.wait_for_server(timeout_sec=10):
            raise TimeoutError("planner action")
        def measure(label):
            begin = time.monotonic_ns()
            clock = dict(requested=time.time_ns()//1000000)
            req = LoadMap.Request()
            req.map_url = str(Path(label+".yaml").resolve())
            res = wait(node, loader.call_async(req))
            if res.result:
                raise RuntimeError(f"LoadMap result {res.result}")
            expected = grid(label)
            deadline = time.monotonic()+5
            while True:
                cost = wait(node, costs.call_async(GetCostmap.Request())).map
                if (maps and maps[-1].info.map_load_time == res.map.info.map_load_time
                        and cost.metadata.size_x == W and cost.metadata.size_y == H
                        and all((v == 254 if expected[i//W][i%W]=="#" else v < 254)
                                for i,v in enumerate(cost.data))):
                    break
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"costmap {label}: {cost.metadata.size_x}, {set(cost.data)}")
                time.sleep(0.03)
            assert all((v == 100 if expected[i//W][i%W]=="#" else v == 0)
                       for i,v in enumerate(maps[-1].data))
            actual_grid = ["".join("#" if v == 254 else "." for v in cost.data[y*W:y*W+W])
                           for y in range(H)]
            if actual_grid != expected or len(maps[-1].data) != W*H:
                raise RuntimeError("unexpected costmap dimensions")
            clock['effective'] = time.time_ns()//1000000
            request = ComputePathToPose.Goal()
            request.use_start = True
            request.start, request.goal = pose(START), pose(GOAL)
            request.planner_id = "GridBased"
            while time.time_ns()//1000000 <= clock['effective']:
                time.sleep(.001)
            clock['started'] = time.time_ns()//1000000
            handle = wait(node, action.send_goal_async(request))
            if not handle.accepted:
                raise RuntimeError("planning rejected")
            response = wait(node, handle.get_result_async())
            path = [[round(q.pose.position.x*10, 5), round(q.pose.position.y*10, 5)]
                    for q in response.result.path.poses]
            stamp = res.map.info.map_load_time
            clock['completed'] = time.time_ns()//1000000
            sample = dict(label=label, clock=clock, costmap=actual_grid, map_stamp=f"{stamp.sec}.{stamp.nanosec:09}",
                          request=bytes(handle.goal_id.uuid).hex(), status=response.status,
                          code=response.result.error_code, path=path,
                          elapsed_ms=round((time.monotonic_ns()-begin)/1e6, 3))
            print("Nav2", label, sample["status"], sample["code"], len(path), sample["elapsed_ms"])
            return sample
        record(measure)
    finally:
        for child in processes:
            child.terminate()
        for child in processes:
            try:
                child.wait(3)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
        node.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("do not disable assertions")
    def collect(measure):
        samples = [measure(k) for _ in range(10 if "matrix" in sys.argv else 1) for k in "ABC"]
        Path("samples.json").write_text(json.dumps(samples, separators=(",", ":")))
    run(collect)
