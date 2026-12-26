"""Collect the two rolling orders using unmodified ROS 2 Jazzy CLI nodes."""
import json
import os
from pathlib import Path
import signal
import subprocess
import tempfile
import time

import rclpy
from ros_capture import discovered, environment


def run():
    topic = "/preflight_wave"
    rclpy.init()
    node = rclpy.create_node("order_observer")
    procs = {}
    def stop(unit):
        if unit in procs:
            process,log = procs.pop(unit)
            process.send_signal(signal.SIGINT)
            try:
                process.wait(5)
            except subprocess.TimeoutExpired:
                process.terminate()
                process.wait(5)
            log.close()

    def launch(unit, policy):
        stop(unit)
        args = ["pub",topic,"std_msgs/msg/String","{data: wave}","-r","10"] if unit=="tx" else [
            "echo",topic,"std_msgs/msg/String","--field","data"]
        log = tempfile.TemporaryFile()
        p = subprocess.Popen(["ros2","topic",*args,"--qos-reliability",policy.lower()],
            stdout=log,stderr=log,env=dict(os.environ,PYTHONUNBUFFERED="1"))
        procs[unit]=p,log

    def counts(unit):
        p,stream=procs[unit]
        data=os.pread(stream.fileno(),200000,0).decode(errors="replace")
        if p.poll() is not None:
            raise RuntimeError(data[-1000:])
        return data.count("publishing #") if unit=="tx" else data.splitlines().count("wave")

    cases=[]
    try:
        if discovered(node,topic,"publisher") or discovered(node,topic,"subscription"):
            raise RuntimeError("busy topic")
        for order in (["tx","rx"],["rx","tx"]):
            states=[]
            policies=dict(tx="RELIABLE",rx="RELIABLE")
            launch("rx",policies["rx"])
            launch("tx",policies["tx"])
            for step in range(3):
                if step:
                    unit=order[step-1]
                    policies[unit]="BEST_EFFORT"
                    launch(unit,policies[unit])
                end=time.monotonic()+14
                while True:
                    rclpy.spin_once(node,timeout_sec=0.1)
                    tx=discovered(node,topic,"publisher")
                    rx=discovered(node,topic,"subscription")
                    counts("tx")
                    counts("rx")
                    if len(tx)==len(rx)==1 and (tx[0]["reliability"],rx[0]["reliability"])==(
                            policies["tx"],policies["rx"]):
                        break
                    if time.monotonic()>end:
                        raise TimeoutError((tx,rx))
                time.sleep(0.9)
                tx=discovered(node,topic,"publisher")
                rx=discovered(node,topic,"subscription")
                if len(tx)!=1 or len(rx)!=1 or not all(r["node"].startswith("/") and
                        "UNKNOWN" not in r["node"] for r in tx+rx):
                    raise RuntimeError("unstable discovery")
                sent,got=counts("tx"),counts("rx")
                time.sleep(1.4)
                sent,got=counts("tx")-sent,counts("rx")-got
                print(order,step,sent,got,flush=True)
                if sent<4 or (got>0)!=(order!=["tx","rx"] or step!=1):
                    raise RuntimeError("unexpected counts")
                states.append(dict(sent=sent,received=got,tx=tx[0],rx=rx[0]))
            cases.append(dict(order=order,states=states))
            for unit in list(procs):
                stop(unit)
        Path("wave.json").write_text(json.dumps(dict(ros2topic=subprocess.check_output(["dpkg-query","-W","ros-jazzy-ros2topic"],text=True).strip(),cases=cases,environment=environment(node,"ros2cli-jazzy/v1")),indent=2)+"\n")
    finally:
        for unit in list(procs):
            stop(unit)
        node.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    run()
