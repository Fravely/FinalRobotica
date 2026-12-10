"""Panel de control del JetCobot para el GranPrix.

Un solo proceso es dueño del puerto serie del brazo y de la cámara. El panel web solo
envía órdenes a ese proceso, así nunca hay dos programas peleando por /dev/ttyUSB0.
"""

VERSION = "1.0.0"
