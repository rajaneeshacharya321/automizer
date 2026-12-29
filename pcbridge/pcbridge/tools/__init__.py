from . import agents, auralis, automation, browser, clipboard, code, dev, files, input, network, ops, phone, review, scout, screen, shell, system, windows


def register_all(server, ctx):
    # system reads ctx.processes (made by ops), code reads ctx.workspace (made by files): keep this order.
    # network needs ctx.workspace too and registers nothing unless [network] git / http is switched on.
    # review reads ctx.scout (made by scout). automation reads ctx.agents and ctx.limit_switch (made by agents).
    # auralis reads ctx.agents and ctx.workspace and registers nothing until [auralis] url and config_file are set.
    for mod in (screen, input, windows, clipboard, shell, browser, files, dev, ops, system, network, scout, review, code, agents, phone, automation,
                auralis):
        mod.register(server, ctx)
