"""Servicios de parámetros (los que tiene cada nodo de ROS 2)."""


class _Lista:
    _campos = ()

    def __init__(self, **kw):
        for c in self._campos:
            setattr(self, c, list(kw.pop(c, [])))
        if kw:
            raise AttributeError(f"{type(self).__name__} no tiene {sorted(kw)}")


class SetParameters:
    _nombre = 'set_parameters'

    class Request(_Lista):
        _campos = ('parameters',)

    class Response(_Lista):
        _campos = ('results',)


class GetParameters:
    _nombre = 'get_parameters'

    class Request(_Lista):
        _campos = ('names',)

    class Response(_Lista):
        _campos = ('values',)
