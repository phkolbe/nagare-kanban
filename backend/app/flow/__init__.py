"""The flow engine: dwell intervals, flow metrics, impact, XmR, forecast and simulation.

The numbers come from the ``kawa`` package (its core since KAWA-103, its flow model since
KAWA-104). What lives here is the Nagare's side: sentences, chart shapes and rounding, plus
the readers of the database.

**Importing the calculation does not import the database** (KAWA-104). ``intervals``,
``metrics``, ``forecast``, ``xmr``, ``impact`` and ``kmm`` are plain arithmetic over what they
are given; the SQL is in :mod:`.adapter`, which they only reach when someone hands them a
session. ``tests/test_flow_importacao.py`` keeps it so. This file imports nothing: name the
module you need (``from .flow.metrics import MetricsContext``).

``delivery``, ``process`` and ``agents`` are the DevOps side and read their own tables.
"""
