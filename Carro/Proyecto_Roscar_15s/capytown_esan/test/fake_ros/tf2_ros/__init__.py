from geometry_msgs.msg import TransformStamped


class TransformBroadcaster:
    def __init__(self, node):
        self._pub = node.create_publisher(TransformStamped, '/tf', 10)

    def sendTransform(self, t):
        if not isinstance(t, TransformStamped):
            raise TypeError('sendTransform espera TransformStamped')
        self._pub.publish(t)
