"""ROS 2 DDS transport for the isolated, immutable simulator. No actuator topics."""

import base64
import hashlib
import json
import time
import uuid
from collections import deque

from .camera import HEIGHT, WIDTH, capture, decode_frame, png
from .environment import PLACES, SCENES, navigate, recover
from .verification import audit_navigation, audit_trace

PREFIX = "/p8/sim"


def process_request(request, now):
    if (not isinstance(request, dict) or set(request) != {"id", "expires", "command", "args"}
            or not isinstance(request["id"], str) or type(request["expires"]) not in (int, float)):
        raise ValueError("Malformed request envelope")
    uuid.UUID(request["id"])
    if not 0 < request["expires"] - now <= 8:
        raise ValueError("Expired or future-dated command")
    args, command = request["args"], request["command"]
    fields = {"navigate": {"scenario", "previous", "destination"},
              "recover": {"scenario", "navigation", "decision"}, "observe": {"scenario", "navigation"}}
    if (not isinstance(command, str) or command not in fields or not isinstance(args, dict)
            or set(args) != fields[command] or not isinstance(args["scenario"], str)
            or args["scenario"] not in SCENES):
        raise ValueError("Unsupported simulated command or arguments")
    scene = SCENES[args["scenario"]]
    if command == "navigate":
        state = args["previous"]
        if args["destination"] not in PLACES or not audit_trace(scene, {"state": state}):
            raise ValueError("Invalid destination or simulation checkpoint")
        return navigate(args["scenario"], state, args["destination"])
    nav = args["navigation"]
    if not isinstance(nav, dict) or not audit_navigation(scene, nav):
        raise ValueError("Invalid navigation receipt")
    if command == "recover":
        return recover(args["scenario"], nav, args["decision"])
    return capture(args["scenario"], nav)


def _types():
    from builtin_interfaces.msg import Time
    from geometry_msgs.msg import PoseStamped
    from rclpy.node import Node
    from sensor_msgs.msg import Image
    from std_msgs.msg import Header, String
    return Node, Time, PoseStamped, Image, Header, String


def _stamp(Time, ms):
    return Time(sec=ms // 1000, nanosec=ms % 1000 * 1000000)


def server_node():
    Node, Time, PoseStamped, Image, Header, String = _types()
    node = Node("p8_indoor_controller")
    receipt = node.create_publisher(String, PREFIX + "/receipt", 16)
    camera = node.create_publisher(Image, PREFIX + "/camera/image_raw", 16)
    pose = node.create_publisher(PoseStamped, PREFIX + "/pose", 16)

    def on_request(msg):
        if len(msg.data) > 20000:
            return
        request = None
        try:
            request = json.loads(msg.data)
            result = process_request(request, time.time())
            if request["command"] == "observe" and result["status"] == "available":
                stamp = _stamp(Time, result["capture_ms"])
                rgb = decode_frame(result)
                camera.publish(Image(header=Header(stamp=stamp, frame_id="camera_optical"), height=HEIGHT,
                                     width=WIDTH, encoding="rgb8", step=WIDTH * 3, data=rgb))
                stamped = PoseStamped()
                stamped.header = Header(stamp=stamp, frame_id="map")
                stamped.pose.position.x, stamped.pose.position.y = map(float, result["map_xy"])
                stamped.pose.orientation.w = 1.0
                pose.publish(stamped)
                result.pop("png_base64")
            response = {"id": request["id"], "result": result}
        except (AttributeError, IndexError, KeyError, ValueError, TypeError, OverflowError, RecursionError) as error:
            if not isinstance(request, dict) or not isinstance(request.get("id"), str):
                return
            response = {"id": request["id"], "error": str(error)[:160]}
        receipt.publish(String(data=json.dumps(response, separators=(",", ":"))))

    node.create_subscription(String, PREFIX + "/command", on_request, 16)
    return node


def exchange(command, args, timeout=6):
    """Round trip with bounded time and command expiry. Only simulation checkpoints cross DDS."""
    import rclpy
    from rclpy.context import Context
    from rclpy.executors import SingleThreadedExecutor

    Node, _, PoseStamped, Image, _, String = _types()
    ident = str(uuid.uuid4())
    context = Context()
    rclpy.init(context=context)
    node = Node("p8_client_" + ident.replace("-", ""), context=context)
    executor = SingleThreadedExecutor(context=context)
    executor.add_node(node)
    pictures, poses, receipts = deque(maxlen=16), deque(maxlen=16), []
    publisher = node.create_publisher(String, PREFIX + "/command", 16)

    def receipt(msg):
        if len(msg.data) > 20000:
            return
        try:
            record = json.loads(msg.data)
            if isinstance(record, dict) and record.get("id") == ident:
                receipts[:] = [record]
        except (ValueError, RecursionError):
            pass

    def picture(msg):
        if (msg.header.frame_id == "camera_optical" and msg.encoding == "rgb8" and msg.height == HEIGHT
                and msg.width == WIDTH and msg.step == WIDTH * 3 and len(msg.data) == WIDTH * HEIGHT * 3):
            pictures.append((msg.header.stamp, png(bytes(msg.data))))

    def pose(msg):
        if msg.header.frame_id == "map":
            poses.append((msg.header.stamp, [msg.pose.position.x, msg.pose.position.y]))

    node.create_subscription(String, PREFIX + "/receipt", receipt, 16)
    node.create_subscription(Image, PREFIX + "/camera/image_raw", picture, 16)
    node.create_subscription(PoseStamped, PREFIX + "/pose", pose, 16)
    deadline = time.monotonic() + timeout
    packet = String(data=json.dumps({"id": ident, "command": command, "args": args,
                                    "expires": time.time() + timeout}, separators=(",", ":")))
    last_send = 0.0
    try:
        while time.monotonic() < deadline:
            now = time.monotonic()
            if now - last_send > .5 and publisher.get_subscription_count():
                publisher.publish(packet)
                last_send = now
            executor.spin_once(timeout_sec=.05)
            if not receipts:
                continue
            response = receipts[0]
            if "error" in response:
                raise ValueError(response["error"])
            result = response["result"]
            if command != "observe" or result["status"] != "available":
                return result
            expected_time = result["capture_ms"] * 1000000
            matching_pose = any(ts.sec * 10**9 + ts.nanosec == expected_time and xy == result["map_xy"]
                                for ts, xy in poses)
            for ts, data in pictures:
                if (matching_pose and ts.sec * 10**9 + ts.nanosec == expected_time
                        and hashlib.sha256(data).hexdigest() == result["sha256"]):
                    return {**result, "png_base64": base64.b64encode(data).decode("ascii")}
        raise TimeoutError("Timed out waiting for simulated controller, synchronized pose, or RGB frame")
    finally:
        executor.remove_node(node)
        node.destroy_node()
        executor.shutdown()
        rclpy.shutdown(context=context)


def serve():
    import rclpy
    from rclpy.executors import ExternalShutdownException
    rclpy.init()
    node = server_node()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    serve()
