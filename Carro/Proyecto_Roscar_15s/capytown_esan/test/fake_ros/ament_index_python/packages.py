import os
RAIZ = os.environ.get('FAKE_SHARE', '')
def get_package_share_directory(nombre):
    return RAIZ
def get_package_prefix(nombre):
    return RAIZ
