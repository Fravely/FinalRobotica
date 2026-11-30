"""Mensajes falsos con la misma verificación de tipos que rosidl_generator_py."""
import array


class Msg:
    _campos = {}
    _tipo = ''

    def __init__(self, **kw):
        for k, spec in self._campos.items():
            object.__setattr__(self, '_' + k, _defecto(spec))
        for k, v in kw.items():
            setattr(self, k, v)

    def __setattr__(self, k, v):
        spec = self._campos.get(k)
        if spec is None:
            raise AttributeError(f"'{type(self).__name__}' no tiene el campo '{k}'")
        _verificar(type(self).__name__, k, spec, v)
        object.__setattr__(self, '_' + k, v)

    def __getattr__(self, k):
        if k in type(self)._campos:
            return object.__getattribute__(self, '_' + k)
        raise AttributeError(f"'{type(self).__name__}' no tiene el campo '{k}'")

    def __repr__(self):
        return f"{type(self).__name__}({', '.join(f'{k}={getattr(self, k)!r}' for k in self._campos)})"


def _defecto(spec):
    if spec == 'float':
        return 0.0
    if spec == 'int':
        return 0
    if spec == 'bool':
        return False
    if spec == 'str':
        return ''
    if spec == 'bytes':
        return b''
    if isinstance(spec, tuple) and spec[0] == 'farr':
        return array.array('d', [0.0] * spec[1])
    if isinstance(spec, type):
        return spec()
    raise TypeError(spec)


def _verificar(cls, k, spec, v):
    if spec == 'float':
        ok = isinstance(v, float)
    elif spec == 'int':
        ok = isinstance(v, int) and not isinstance(v, bool)
    elif spec == 'bool':
        ok = isinstance(v, bool)
    elif spec == 'str':
        ok = isinstance(v, str)
    elif spec == 'bytes':
        ok = isinstance(v, (bytes, bytearray, list, array.array))
    elif isinstance(spec, tuple):
        ok = len(v) == spec[1] and all(isinstance(x, float) for x in v)
    else:
        ok = isinstance(v, spec)
    if not ok:
        raise AssertionError(f"The '{k}' field of {cls} must be of type '{spec}' (got {type(v).__name__})")


def mensaje(nombre, tipo, campos):
    return type(nombre, (Msg,), {'_campos': campos, '_tipo': tipo})
