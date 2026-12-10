"""Cambios puntuales en archivos YAML sin perder los comentarios (wheel_params.yaml,
carrera.yaml): se reemplaza solo el valor de la línea de cada clave.

    editar_archivo("config/carrera.yaml", [(("calibracion", "cd_inicial"), 1.0123)])

Reglas:
  * Busca la clave siguiendo la ruta por indentación (bloques `seccion:` anidados). Mantiene
    el comentario de la línea y, si se puede, la columna donde empieza.
  * Si la clave no existe, la agrega al final de su sección (o, para una clave de primer
    nivel, después de `despues_de` o al final del archivo).
  * Conserva los fines de línea del archivo (CRLF o LF).
  * Antes de escribir, vuelve a leer el texto con yaml.safe_load y comprueba que cada clave
    quedó con el valor pedido; si no, no toca el archivo.
  * Escribe en un temporal y lo reemplaza (atómico); deja la versión anterior en `.bak` y
    devuelve el archivo a su dueño (el contenedor corre como root).

Solo para valores simples (números, textos, booleanos) y mapas en una línea ({x: 1, y: 2}).
"""
from __future__ import annotations

import math
import os
import re
import shutil
import tempfile


def _mismo_dueno(ruta: str, st) -> None:
    """El contenedor corre como root: el archivo nuevo vuelve al dueño del original (pi en la
    Pi), así se puede seguir editando desde fuera de Docker."""
    try:
        os.chown(ruta, st.st_uid, st.st_gid)
    except (OSError, AttributeError):
        pass

_CLAVE = re.compile(r"^(?P<ind>[ \t]*)(?P<q>['\"]?)(?P<clave>[^'\"#:\n][^:#\n]*?)(?P=q)[ \t]*:(?P<resto>.*)$")


class ErrorYaml(ValueError):
    pass


def a_yaml(v, decimales: int | None = None) -> str:
    """Valor Python -> texto YAML de una línea."""
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        if not math.isfinite(v):
            raise ErrorYaml(f"valor no finito: {v}")
        if decimales is not None:
            s = f"{v:.{decimales}f}"
        else:
            s = repr(round(v, 6))
        return s if any(c in s for c in ".en") else s + ".0"
    if isinstance(v, dict):
        return "{" + ", ".join(f"{k}: {a_yaml(x, decimales)}" for k, x in v.items()) + "}"
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(a_yaml(x, decimales) for x in v) + "]"
    s = str(v)
    if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_./-]*", s) and s.lower() not in (
            "true", "false", "null", "yes", "no", "on", "off", "~"):
        return s
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _partir(linea: str):
    """(indent, clave, valor, comentario) de una línea `clave: valor  # comentario`."""
    cuerpo = linea.rstrip("\r\n")
    m = _CLAVE.match(cuerpo)
    if not m or cuerpo.lstrip().startswith(("#", "-")):
        return None
    resto = m.group("resto")
    comentario = ""
    en_comilla = None
    for i, ch in enumerate(resto):
        if ch in "'\"":
            en_comilla = None if en_comilla == ch else (en_comilla or ch)
        elif ch == "#" and en_comilla is None and (i == 0 or resto[i - 1] in " \t"):
            comentario = resto[i:]
            resto = resto[:i]
            break
    return m.group("ind"), m.group("clave").strip(), resto, comentario


def _sangria(linea: str) -> int:
    return len(linea) - len(linea.lstrip(" \t"))


def _es_contenido(linea: str) -> bool:
    s = linea.strip()
    return bool(s) and not s.startswith("#")


def _buscar(lineas: list[str], ruta: tuple, inicio: int = 0, fin: int | None = None,
            nivel: int = -1):
    """Índice de la línea de ruta[0] dentro de [inicio, fin) con sangría > nivel (y la
    mínima del bloque). Devuelve (indice, sangria) o (None, sangria_del_bloque)."""
    fin = len(lineas) if fin is None else fin
    sang_bloque = None
    for i in range(inicio, fin):
        ln = lineas[i]
        if not _es_contenido(ln):
            continue
        s = _sangria(ln)
        if s <= nivel:
            break
        if sang_bloque is None:
            sang_bloque = s
        if s != sang_bloque:
            continue
        p = _partir(ln)
        if p and p[1] == ruta[0]:
            return i, s
    return None, sang_bloque


def _fin_bloque(lineas: list[str], i: int) -> int:
    """Primera línea después del bloque que abre lineas[i] (sus hijos más sangrados)."""
    s0 = _sangria(lineas[i])
    j = i + 1
    ultimo = i
    while j < len(lineas):
        if _es_contenido(lineas[j]):
            if _sangria(lineas[j]) <= s0:
                break
            ultimo = j
        j += 1
    return ultimo + 1


def fijar(texto: str, ruta, valor_yaml: str, despues_de: str | None = None,
          comentario_nuevo: str = "") -> str:
    """Devuelve `texto` con la clave `ruta` (tupla) puesta en `valor_yaml` (ya en YAML).
    `comentario_nuevo` se agrega solo si la clave no existía."""
    if isinstance(ruta, str):
        ruta = (ruta,)
    ruta = tuple(ruta)
    eol = "\r\n" if "\r\n" in texto else "\n"
    lineas = texto.splitlines(keepends=True)
    if lineas and not lineas[-1].endswith(("\n", "\r")):
        lineas[-1] += eol
    inicio, fin, nivel = 0, len(lineas), -1
    padre = None
    for k, clave in enumerate(ruta):
        i, sang = _buscar(lineas, (clave,), inicio, fin, nivel)
        ultimo = k == len(ruta) - 1
        if i is None:
            if not ultimo:
                raise ErrorYaml(f"no existe la sección {'.'.join(ruta[:k + 1])}")
            # clave nueva al final de su sección
            if padre is None:
                sang = 0
                pos = len(lineas)
                if despues_de:
                    j, _ = _buscar(lineas, (despues_de,), 0, len(lineas), -1)
                    if j is not None:
                        pos = _fin_bloque(lineas, j)
            else:
                sang = sang if sang is not None else _sangria(lineas[padre]) + 2
                pos = _fin_bloque(lineas, padre)
            linea = " " * sang + f"{clave}: {valor_yaml}"
            if comentario_nuevo:
                linea = linea.ljust(24) + "  # " + comentario_nuevo.lstrip("# ")
            lineas.insert(pos, linea + eol)
            return "".join(lineas)
        if ultimo:
            ind, _, valor_viejo, comentario = _partir(lineas[i])
            if not valor_viejo.strip():
                # era un bloque (montaje:\n  x: ...): el valor nuevo va en una línea
                del lineas[i + 1:_fin_bloque(lineas, i)]
            base = lineas[i].rstrip("\r\n")
            m = _CLAVE.match(base)
            cabeza = base[:m.start("resto")]
            nuevo = cabeza + " " + valor_yaml
            if comentario:
                # conserva la columna del comentario si cabe
                col = len(cabeza) + len(valor_viejo)
                hueco = max(1, col - len(nuevo))
                nuevo = nuevo + " " * hueco + comentario
            lineas[i] = nuevo + eol
            return "".join(lineas)
        padre = i
        inicio, fin, nivel = i + 1, _fin_bloque(lineas, i), sang
    return "".join(lineas)


def _leer_ruta(dic, ruta):
    d = dic
    for k in ruta:
        if not isinstance(d, dict) or k not in d:
            return KeyError
        d = d[k]
    return d


def _iguales(a, b) -> bool:
    if isinstance(a, dict) and isinstance(b, dict):
        return set(a) == set(b) and all(_iguales(a[k], b[k]) for k in a)
    if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool):
        return math.isclose(float(a), float(b), rel_tol=1e-6, abs_tol=1e-9)
    return a == b


def destinos(ruta: str) -> list[str]:
    """Archivos reales a escribir para `ruta`: el destino del enlace (con --symlink-install
    share/ apunta a src/) y, si se lanzó una copia de install/, también el de src/ para que
    sobreviva a `colcon build`."""
    real = os.path.realpath(ruta)
    out = [real]
    m = re.match(r"^(?P<ws>.*)/install/(?P<pkg>[^/]+)/share/(?P=pkg)/(?P<rel>.+)$", real)
    if m:
        src = os.path.join(m.group("ws"), "src", m.group("pkg"), m.group("rel"))
        if os.path.exists(src) and os.path.realpath(src) != real:
            out.append(os.path.realpath(src))
    return out


def editar_archivo(ruta: str, cambios: list, despues_de: str | None = None,
                   decimales: int | None = None, respaldo: bool = True,
                   comentarios: dict | None = None) -> list[str]:
    """Aplica `cambios` = [(ruta_clave, valor_python), ...] a `ruta` (y a su copia de src/).
    Devuelve la lista de archivos escritos. Lanza ErrorYaml si algo no cuadra (no escribe).
    `comentarios` = {ruta_clave: texto} para las claves que haya que crear."""
    import yaml
    escritos = []
    for archivo in destinos(ruta):
        if not os.path.exists(archivo):
            raise ErrorYaml(f"no existe {archivo}")
        with open(archivo, "r", encoding="utf-8", newline="") as f:
            texto = f.read()
        nuevo = texto
        for clave, valor in cambios:
            clave = (clave,) if isinstance(clave, str) else tuple(clave)
            com = (comentarios or {}).get(clave, (comentarios or {}).get(clave[-1], ""))
            nuevo = fijar(nuevo, clave, a_yaml(valor, decimales), despues_de=despues_de,
                          comentario_nuevo=com)
        try:
            datos = yaml.safe_load(nuevo) or {}
        except yaml.YAMLError as e:
            raise ErrorYaml(f"{os.path.basename(archivo)} quedaría inválido: {e}") from e
        for clave, valor in cambios:
            clave = (clave,) if isinstance(clave, str) else tuple(clave)
            leido = _leer_ruta(datos, clave)
            esperado = yaml.safe_load(a_yaml(valor, decimales))
            if leido is KeyError or not _iguales(leido, esperado):
                raise ErrorYaml(f"{os.path.basename(archivo)}: {'.'.join(map(str, clave))} no quedó en "
                                f"{esperado!r} (quedó {leido!r}); no se escribió nada")
        if nuevo == texto:
            escritos.append(archivo)
            continue
        carpeta = os.path.dirname(archivo)
        st = os.stat(archivo)
        if respaldo:
            shutil.copy2(archivo, archivo + ".bak")
            _mismo_dueno(archivo + ".bak", st)
        fd, tmp = tempfile.mkstemp(prefix=".tmp_", suffix=".yaml", dir=carpeta)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
                f.write(nuevo)
            try:
                shutil.copymode(archivo, tmp)
            except OSError:
                pass
            os.replace(tmp, archivo)
            _mismo_dueno(archivo, st)
        except BaseException:
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise
        escritos.append(archivo)
    return escritos


def escribir_texto(ruta: str, texto: str, respaldo: bool = True) -> list[str]:
    """Reemplaza el archivo completo (camara.yaml), con .bak y escritura atómica."""
    import yaml
    yaml.safe_load(texto)  # que sea YAML válido
    escritos = []
    for archivo in destinos(ruta) if os.path.exists(ruta) else [os.path.abspath(ruta)]:
        carpeta = os.path.dirname(archivo)
        os.makedirs(carpeta, exist_ok=True)
        eol = "\n"
        st = os.stat(archivo) if os.path.exists(archivo) else os.stat(carpeta)
        if os.path.exists(archivo):
            with open(archivo, "r", encoding="utf-8", newline="") as f:
                viejo = f.read()
            eol = "\r\n" if "\r\n" in viejo else "\n"
            if respaldo:
                shutil.copy2(archivo, archivo + ".bak")
                _mismo_dueno(archivo + ".bak", st)
        cuerpo = texto.replace("\r\n", "\n").replace("\n", eol)
        fd, tmp = tempfile.mkstemp(prefix=".tmp_", suffix=".yaml", dir=carpeta)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
                f.write(cuerpo)
            os.replace(tmp, archivo)
            _mismo_dueno(archivo, st)
        except BaseException:
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise
        escritos.append(archivo)
    return escritos
