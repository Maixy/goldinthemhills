import numpy as np
import pandas as pd

from gold.score.features import Network


def _chain():
    # 3 -> 2 -> 1 (outlet), plus a tributary 4 -> 2. HydroSeq grows upstream.
    return pd.DataFrame({
        "HydroSeq": [1, 2, 3, 4],
        "DnHydroSeq": [0, 1, 2, 2],
        "UpHydroSeq": [2, 3, 0, 0],
        "LengthKM": [1.0, 1.0, 1.0, 1.0],
    })


def test_accumulate_flows_downstream_with_decay():
    net = Network(_chain())
    local = np.array([0.0, 0.0, 1.0, 0.0])  # a mine on the top reach
    acc = net.accumulate(local, decay_km=1.0)
    k = np.exp(-1.0)
    assert np.isclose(acc[2], 1.0)
    assert np.isclose(acc[1], k)
    assert np.isclose(acc[0], k * k)
    assert acc[3] == 0.0  # nothing flows up a tributary


def test_inflows_mark_confluences():
    net = Network(_chain())
    assert net.inflows.tolist() == [1, 2, 0, 0]
