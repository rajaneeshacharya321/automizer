from . import browser, clipboard, code, dev, files, input, network, ops, scout, screen, shell, system, windows


def register_all(server, ctx):
    # system reads ctx.processes (made by ops), code reads ctx.workspace (made by files): keep this order.
    # network needs ctx.workspace too and registers nothing unless [network] git / http is switched on.
    for mod in (screen, input, windows, clipboard, shell, browser, files, dev, ops, system, network, scout, code):
        mod.register(server, ctx)
