import numpy as np
def money(side,entry,exit,notional,cost,funding=0):
    """Both fee legs use actual transacted notional. Funding is signed cash paid to the position."""
    qty=notional/entry;turnover=qty*(entry+exit)
    gross=side*qty*(exit-entry)
    fees=turnover*4.5e-4;slippage=turnover*(cost/2-4.5)*1e-4
    return qty,gross,fees,slippage,gross-fees-slippage+funding
def crosses_funding(entry,exit):
    return entry//3600000!=exit//3600000
def past_liquid(receipt,submit,notional,price,volume):
    return (receipt<=submit)&(notional<=.01*price*volume)
def exits(origin,lag,shift):
    return origin+300000+(lag*60000 if shift else 0)

