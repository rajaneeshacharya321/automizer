from . import browser, clipboard, code, dev, files, input, ops, screen, shell, system, windows


def register_all(server, ctx):
    # system reads ctx.processes (made by ops), code reads ctx.workspace (made by files): keep this order
    for mod in (screen, input, windows, clipboard, shell, browser, files, dev, ops, system, code):
        mod.register(server, ctx)
