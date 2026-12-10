from _msgbase import mensaje
from std_msgs.msg import Header
from geometry_msgs.msg import PoseWithCovariance, TwistWithCovariance
Odometry = mensaje('Odometry', 'nav_msgs/msg/Odometry', {'header': Header, 'child_frame_id': 'str', 'pose': PoseWithCovariance, 'twist': TwistWithCovariance})
