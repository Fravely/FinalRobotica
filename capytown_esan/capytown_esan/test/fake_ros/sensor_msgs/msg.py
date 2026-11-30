from _msgbase import mensaje
from std_msgs.msg import Header
from geometry_msgs.msg import Vector3, Quaternion
Imu = mensaje('Imu', 'sensor_msgs/msg/Imu', {'header': Header, 'orientation': Quaternion, 'orientation_covariance': ('farr', 9),
    'angular_velocity': Vector3, 'angular_velocity_covariance': ('farr', 9), 'linear_acceleration': Vector3, 'linear_acceleration_covariance': ('farr', 9)})
BatteryState = mensaje('BatteryState', 'sensor_msgs/msg/BatteryState', {'header': Header, 'voltage': 'float', 'temperature': 'float',
    'current': 'float', 'charge': 'float', 'capacity': 'float', 'design_capacity': 'float', 'percentage': 'float',
    'power_supply_status': 'int', 'power_supply_health': 'int', 'power_supply_technology': 'int', 'present': 'bool',
    'location': 'str', 'serial_number': 'str'})
Image = mensaje('Image', 'sensor_msgs/msg/Image', {'header': Header, 'height': 'int', 'width': 'int', 'encoding': 'str',
    'is_bigendian': 'int', 'step': 'int', 'data': 'bytes'})
