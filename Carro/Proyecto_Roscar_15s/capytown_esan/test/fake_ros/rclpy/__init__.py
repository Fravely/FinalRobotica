"""rclpy falso: un solo proceso, bus de tópicos en memoria, temporizadores en tiempo real.

Cumple lo que usan los nodos del paquete. Además verifica que publicadores y
suscriptores del mismo tópico usen el mismo tipo de mensaje."""
import heapq
import threading
import time

_ok = False
_lock = threading.RLock()
_topicos = {}    # nombre -> {'tipo': cls, 'subs': [Sub], 'pubs': n}
_nodos = []
_cola = []       # (callback, msg)
PARAMETROS = {}  # nombre_nodo -> {param: valor}  (como los de launch)


def init(args=None):
    global _ok
    _ok = True


def ok():
    return _ok


def shutdown():
    global _ok
    _ok = False


def try_shutdown():
    shutdown()


def reiniciar():
    global _ok
    with _lock:
        _topicos.clear()
        _nodos.clear()
        _cola.clear()
    _ok = True


def _registrar(nombre, tipo):
    t = _topicos.setdefault(nombre, {'tipo': tipo, 'subs': [], 'pubs': 0})
    if t['tipo'] is not tipo:
        raise TypeError(f'tópico {nombre}: tipo {tipo._tipo} distinto de {t["tipo"]._tipo}')
    return t


def _publicar(nombre, msg):
    with _lock:
        t = _topicos.get(nombre)
        if not t:
            return
        for s in t['subs']:
            _cola.append((s.cb, msg))


def _procesar(nodos, timeout):
    """Corre los temporizadores vencidos y los mensajes en cola de esos nodos."""
    hecho = False
    ahora = time.monotonic()
    for n in nodos:
        for tm in n._timers:
            if tm.activo and ahora >= tm.siguiente:
                tm.siguiente = max(tm.siguiente + tm.periodo, ahora)
                tm.cb()
                hecho = True
    while True:
        with _lock:
            item = None
            for i, (cb, m) in enumerate(_cola):
                if getattr(cb, '__self__', None) in nodos or any(cb in [s.cb for s in n._subs] for n in nodos):
                    item = _cola.pop(i)
                    break
        if item is None:
            break
        item[0](item[1])
        hecho = True
    if not hecho and timeout:
        time.sleep(min(timeout, 0.002))
    return hecho


def spin_once(node, timeout_sec=None):
    _procesar([node], timeout_sec or 0.0)


def spin(node):
    while _ok:
        _procesar([node], 0.002)


def spin_varios(nodos, segundos, parar=None):
    fin = time.monotonic() + segundos
    while _ok and time.monotonic() < fin:
        _procesar(nodos, 0.002)
        if parar and parar():
            break


def spin_until_future_complete(node, fut, timeout_sec=None):
    pass
