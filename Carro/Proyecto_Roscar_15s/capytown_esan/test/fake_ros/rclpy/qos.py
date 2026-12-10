class QoSProfile:
    def __init__(self, **kw):
        self.__dict__.update(kw)
qos_profile_sensor_data = QoSProfile(depth=5, reliability='best_effort')
