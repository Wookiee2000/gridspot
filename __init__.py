def classFactory(iface):
    from .plugin import HamLoggerPlugin
    return HamLoggerPlugin(iface)
