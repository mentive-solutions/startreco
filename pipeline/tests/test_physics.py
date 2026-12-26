import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import numpy as np
from startreco import physics


def valley(h=40, w=60):
    """Vale em V com rio no centro (coluna 30)."""
    x = np.abs(np.arange(w) - w // 2).astype(np.float32) * 0.5
    return np.repeat(x[None, :], h, 0)


def test_barrier_equals_hand_in_open_valley():
    hand = valley(); src = hand == 0
    B, R = physics.barrier_height(hand, src)
    assert np.allclose(B, hand)
    assert (R[src] > 0).all()


def test_levee_blocks_until_overtopped():
    hand = valley(); hand[:, 35] = 5.0  # dique de 5 m à direita do rio
    src = hand == 0
    B, _ = physics.barrier_height(hand, src)
    behind = B[:, 36:40]
    assert (behind >= 5.0).all(), "pixel atrás do dique só inunda acima da crista"
    assert np.allclose(B[:, 25:30], hand[:, 25:30])


def test_closed_basin_without_river_is_dry():
    hand = valley(); src = hand == 0
    hand[5:10, 0:5] = 0.2  # bacia baixa isolada por terreno alto
    hand[4, 0:6] = 30; hand[10, 0:6] = 30; hand[4:11, 5] = 30
    B, _ = physics.barrier_height(hand, src)
    assert (B[5:10, 0:5] >= 29).all()


def test_volume_limits_level_and_min_depth():
    hand = valley(); src = hand == 0
    B, R = physics.barrier_height(hand, src)
    area = np.full(hand.shape, 0.81, np.float32)
    reach = physics.Reaches(B, R, area)
    small = reach.level_for_volume({1: 1e5})[1]
    big = reach.level_for_volume({1: 1e8})[1]
    assert 0 < small < big <= physics.HMAX
    depth = reach.flood({1: small})
    cls = physics.depth_classes(depth)
    assert cls[src].min() >= 0 and (depth >= 0).all()
    # volume conferido: soma da lâmina × área = volume pedido
    vol = (reach.flood({1: big}) * area * 1e6).sum()
    assert abs(vol - 1e8) / 1e8 < 0.02


def test_apply_respects_physics():
    hand = valley(); hand[:, 35] = 5.0; src = hand == 0
    B, R = physics.barrier_height(hand, src)
    reach = physics.Reaches(B, R, np.full(hand.shape, 0.81, np.float32))
    prob = np.ones(hand.shape, np.float32)  # a rede "acha" que tudo inunda
    cls, depth = physics.apply(prob, B, reach, {1: 2.0})
    assert cls[:, 36:40].max() == 0, "atrás do dique não inunda com nível de 2 m"
    assert cls[:, 29:31].min() == 3


def test_segment_labels_split_network():
    import numpy as np
    from startreco import physics
    src = np.zeros((10, 40), bool); src[5, :] = True
    one = physics.segment_labels(src)
    seg = physics.segment_labels(src, seg_px=10)
    assert len(np.unique(one[one > 0])) == 1 and len(np.unique(seg[seg > 0])) == 4 and (seg[~src] == 0).all()
