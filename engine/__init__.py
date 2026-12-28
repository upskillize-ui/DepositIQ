"""DepositIQ match engine.

Plain Python. No web framework and no database imports, so every formula can be
tested on its own. The engine selects, scores and ranks. Nothing else in the
application is allowed to produce a number.
"""
