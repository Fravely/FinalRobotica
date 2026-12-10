import time

import rclpy
from builtin_interfaces.msg import Time


class _Param:
    def __init__(self, nombre, valor):
        self.name = nombre
        self.value = valor


class _Logger:
    def __init__(self, nombre):
        self.nombre = nombre
        self.lineas = []

    def _log(self, nivel, txt, **kw):
        self.lineas.append((nivel, txt))
        if nivel != 'debug':
            print(f'[{nivel}] [{self.nombre}]: {txt}', flush=True)

    def info(self, t, **kw): self._log('info', t)
    def warn(self, t, **kw): self._log('warn', t)
    def warning(self, t, **kw): self._log('warn', t)
    def error(self, t, **kw): self._log('error', t)
    def debug(self, t, **kw): self._log('debug', t)


class _Ahora:
    def __init__(self):
        self.nanoseconds = time.time_ns()

    def to_msg(self):
        return Time(sec=int(self.nanoseconds // 10**9), nanosec=int(self.nanoseconds % 10**9))

    def __sub__(self, otro):
        d = _Ahora()
        d.nanoseconds = self.nanoseconds - otro.nanoseconds
        return d


class _Reloj:
    def now(self):
        return _Ahora()


class Publisher:
    def __init__(self, nodo, tipo, nombre):
        self.msg_type = tipo
        self.topic_name = nombre
        self._t = rclpy._registrar(nombre, tipo)
        self._t['pubs'] += 1
        self.enviados = 0
        self.ultimo = None

    def publish(self, msg):
        if not isinstance(msg, self.msg_type):
            raise TypeError(f'{self.topic_name}: se publicó {type(msg).__name__} en un tópico {self.msg_type.__name__}')
        self.enviados += 1
        self.ultimo = msg
        rclpy._publicar(self.topic_name, msg)

    def get_subscription_count(self):
        return len(self._t['subs'])


class _Sub:
    def __init__(self, tipo, nombre, cb):
        self.tipo, self.nombre, self.cb = tipo, nombre, cb


class _Timer:
    def __init__(self, periodo, cb):
        self.periodo, self.cb = periodo, cb
        self.siguiente = time.monotonic() + periodo
        self.activo = True

    def cancel(self):
        self.activo = False


class Node:
    def __init__(self, nombre, **kw):
        self._nombre = nombre
        self._params = {}
        self._timers = []
        self._subs = []
        self._log = _Logger(nombre)
        self._cb_params = []
        rclpy._nodos.append(self)

    def get_name(self):
        return self._nombre

    def declare_parameter(self, nombre, valor=None):
        over = rclpy.PARAMETROS.get(self._nombre, {})
        v = over.get(nombre, valor)
        if valor is not None and v is not None and type(v) is not type(valor):
            if isinstance(valor, float) and isinstance(v, int):
                v = float(v)
            else:
                raise TypeError(f'parámetro {nombre}: {type(v).__name__} en vez de {type(valor).__name__}')
        self._params[nombre] = _Param(nombre, v)
        return self._params[nombre]

    def get_parameter(self, nombre):
        return self._params[nombre]

    def add_on_set_parameters_callback(self, cb):
        self._cb_params.append(cb)

    def create_publisher(self, tipo, nombre, qos):
        return Publisher(self, tipo, nombre)

    def create_subscription(self, tipo, nombre, cb, qos):
        t = rclpy._registrar(nombre, tipo)
        s = _Sub(tipo, nombre, cb)
        t['subs'].append(s)
        self._subs.append(s)
        return s

    def create_timer(self, periodo, cb):
        tm = _Timer(periodo, cb)
        self._timers.append(tm)
        return tm

    def create_client(self, tipo, nombre, **k):
        return _Cliente(tipo, nombre)

    def get_clock(self):
        return _Reloj()

    def get_logger(self):
        return self._log

    def get_topic_names_and_types(self):
        return [(n, [t['tipo']._tipo]) for n, t in rclpy._topicos.items() if t['pubs'] > 0]

    def get_node_names(self):
        return [n._nombre for n in rclpy._nodos]

    def destroy_node(self):
        for tm in self._timers:
            tm.activo = False


class _Futuro:
    def __init__(self, resultado):
        self._r = resultado

    def done(self):
        return True

    def result(self):
        return self._r

    def add_done_callback(self, cb):
        cb(self)


class _Cliente:
    """Servicios de parámetros /<nodo>/set_parameters y get_parameters: atiende en el momento
    con los callbacks y parámetros del nodo destino (como el servidor de parámetros de rclpy)."""

    def __init__(self, tipo, nombre):
        self.tipo, self.nombre = tipo, nombre
        partes = nombre.strip('/').split('/')
        self.nodo, self.servicio = partes[0], partes[-1]

    def _destino(self):
        return next((n for n in rclpy._nodos if n._nombre == self.nodo), None)

    def service_is_ready(self):
        return self._destino() is not None

    def wait_for_service(self, timeout_sec=None):
        return self.service_is_ready()

    def call_async(self, req):
        from rcl_interfaces.msg import ParameterValue, SetParametersResult
        n = self._destino()
        if n is None:
            raise RuntimeError(f'servicio {self.nombre} no disponible')
        if self.servicio == 'set_parameters':
            res = self.tipo.Response()
            for p in req.parameters:
                v = p.value
                valor = {1: v.bool_value, 2: v.integer_value, 3: v.double_value, 4: v.string_value}.get(v.type)
                prm = _Param(p.name, valor)
                ok, motivo = True, ''
                for cb in n._cb_params:
                    r = cb([prm])
                    if r is not None and not r.successful:
                        ok, motivo = False, r.reason
                if ok:
                    n._params[p.name] = prm
                res.results.append(SetParametersResult(successful=ok, reason=motivo))
            return _Futuro(res)
        if self.servicio == 'get_parameters':
            res = self.tipo.Response()
            for nombre in req.names:
                prm = n._params.get(nombre)
                val = prm.value if prm is not None else None
                if isinstance(val, float):
                    res.values.append(ParameterValue(type=3, double_value=val))
                elif isinstance(val, bool):
                    res.values.append(ParameterValue(type=1, bool_value=val))
                elif isinstance(val, int):
                    res.values.append(ParameterValue(type=2, integer_value=val))
                else:
                    res.values.append(ParameterValue(type=0))
            return _Futuro(res)
        raise NotImplementedError(self.nombre)
