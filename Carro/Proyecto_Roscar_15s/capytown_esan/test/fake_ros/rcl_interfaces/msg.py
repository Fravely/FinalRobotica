from _msgbase import mensaje
SetParametersResult = mensaje('SetParametersResult', 'rcl_interfaces/msg/SetParametersResult', {'successful': 'bool', 'reason': 'str'})
ParameterValue = mensaje('ParameterValue', 'rcl_interfaces/msg/ParameterValue',
                         {'type': 'int', 'bool_value': 'bool', 'integer_value': 'int', 'double_value': 'float',
                          'string_value': 'str'})
Parameter = mensaje('Parameter', 'rcl_interfaces/msg/Parameter', {'name': 'str', 'value': ParameterValue})


class ParameterType:
    PARAMETER_NOT_SET = 0
    PARAMETER_BOOL = 1
    PARAMETER_INTEGER = 2
    PARAMETER_DOUBLE = 3
    PARAMETER_STRING = 4
