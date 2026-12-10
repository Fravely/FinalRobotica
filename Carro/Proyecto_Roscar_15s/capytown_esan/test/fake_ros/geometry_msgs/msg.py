from _msgbase import mensaje
from std_msgs.msg import Header
Vector3 = mensaje('Vector3', 'geometry_msgs/msg/Vector3', {'x': 'float', 'y': 'float', 'z': 'float'})
Point = mensaje('Point', 'geometry_msgs/msg/Point', {'x': 'float', 'y': 'float', 'z': 'float'})
Quaternion = mensaje('Quaternion', 'geometry_msgs/msg/Quaternion', {'x': 'float', 'y': 'float', 'z': 'float', 'w': 'float'})
_q_init = Quaternion.__init__
def _qi(self, **kw):
    _q_init(self, **kw)
    if 'w' not in kw:
        object.__setattr__(self, '_w', 1.0)
Quaternion.__init__ = _qi
Twist = mensaje('Twist', 'geometry_msgs/msg/Twist', {'linear': Vector3, 'angular': Vector3})
Pose = mensaje('Pose', 'geometry_msgs/msg/Pose', {'position': Point, 'orientation': Quaternion})
PoseStamped = mensaje('PoseStamped', 'geometry_msgs/msg/PoseStamped', {'header': Header, 'pose': Pose})
PoseWithCovariance = mensaje('PoseWithCovariance', 'geometry_msgs/msg/PoseWithCovariance', {'pose': Pose, 'covariance': ('farr', 36)})
TwistWithCovariance = mensaje('TwistWithCovariance', 'geometry_msgs/msg/TwistWithCovariance', {'twist': Twist, 'covariance': ('farr', 36)})
Transform = mensaje('Transform', 'geometry_msgs/msg/Transform', {'translation': Vector3, 'rotation': Quaternion})
TransformStamped = mensaje('TransformStamped', 'geometry_msgs/msg/TransformStamped', {'header': Header, 'child_frame_id': 'str', 'transform': Transform})
