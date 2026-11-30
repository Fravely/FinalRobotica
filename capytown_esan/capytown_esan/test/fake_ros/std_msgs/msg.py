from _msgbase import mensaje
from builtin_interfaces.msg import Time
Header = mensaje('Header', 'std_msgs/msg/Header', {'stamp': Time, 'frame_id': 'str'})
Empty = mensaje('Empty', 'std_msgs/msg/Empty', {})
Bool = mensaje('Bool', 'std_msgs/msg/Bool', {'data': 'bool'})
String = mensaje('String', 'std_msgs/msg/String', {'data': 'str'})
Float32 = mensaje('Float32', 'std_msgs/msg/Float32', {'data': 'float'})
Float64 = mensaje('Float64', 'std_msgs/msg/Float64', {'data': 'float'})
Int32 = mensaje('Int32', 'std_msgs/msg/Int32', {'data': 'int'})
Int16 = mensaje('Int16', 'std_msgs/msg/Int16', {'data': 'int'})
UInt16 = mensaje('UInt16', 'std_msgs/msg/UInt16', {'data': 'int'})
UInt8 = mensaje('UInt8', 'std_msgs/msg/UInt8', {'data': 'int'})
