"""Treina a U-Net do StarTreco no dataset (Release dataset-v1) e exporta para ONNX.

Perda: BCE com alvo suave (gsw_episodic, 0 a 1) + Dice, só nos pixels da máscara. AdamW, semente fixa,
parada antecipada pela perda de validação e limite de tempo. Métricas na validação e no Guaíba:
IoU (limiar 0,5 na predição e alvo > 0,05), AUC e acerto em área construída (lc_built > 0,1).

Uso: python pipeline/train.py --data out/dataset --out out/model [--epochs 40] [--hours 5]
Saída: model.pt, model.onnx (opset 17, conferido com onnxruntime), metrics.json, norm.json.
"""
import argparse, json, logging, os, shutil, sys, time
sys.path.insert(0, os.path.dirname(__file__))
import numpy as np
import torch
from torch import nn
from model import UNet, n_params

log = logging.getLogger("train")
POS_THR = 0.05


def set_seed(s):
    import random
    random.seed(s); np.random.seed(s); torch.manual_seed(s)


def load_split(path):
    d = np.load(path)
    return torch.from_numpy(d["x"].astype(np.float32)), torch.from_numpy(d["y"].astype(np.float32)), \
        torch.from_numpy(d["m"].astype(np.float32))


def loss_fn(logit, y, m, w_dice=1.0):
    bce = nn.functional.binary_cross_entropy_with_logits(logit, y, reduction="none")
    bce = (bce * m).sum() / m.sum().clamp(min=1)
    p = torch.sigmoid(logit) * m
    t = y * m
    dice = 1 - (2 * (p * t).sum() + 1) / (p.sum() + t.sum() + 1)
    return bce + w_dice * dice


def auc(score, label):
    """AUC pelo posto (Mann-Whitney), sem dependências."""
    score = np.asarray(score, np.float64); label = np.asarray(label, bool)
    npos, nneg = label.sum(), (~label).sum()
    if npos == 0 or nneg == 0:
        return float("nan")
    r = np.empty(len(score)); r[np.argsort(score, kind="mergesort")] = np.arange(1, len(score) + 1)
    return float((r[label].sum() - npos * (npos + 1) / 2) / (npos * nneg))


@torch.no_grad()
def evaluate(model, X, Y, M, built_idx=None, built_ch=None, bs=32, max_px=2_000_000, seed=0):
    model.eval()
    inter = union = 0.0; tot_loss = 0.0; n = 0
    bi = bu = 0.0
    sc, lb = [], []
    rng = np.random.default_rng(seed)
    for k in range(0, len(X), bs):
        x, y, m = X[k:k + bs], Y[k:k + bs], M[k:k + bs]
        lo = model(x)
        tot_loss += float(loss_fn(lo, y, m)) * len(x); n += len(x)
        p = torch.sigmoid(lo)
        pr = (p > 0.5) & (m > 0); gt = (y > POS_THR) & (m > 0)
        inter += float((pr & gt).sum()); union += float((pr | gt).sum())
        if built_ch is not None:
            b = (x[:, built_ch:built_ch + 1] > built_idx) & (m > 0)
            bi += float((pr & gt & b).sum()); bu += float(((pr | gt) & b).sum())
        mm = (m > 0).numpy().ravel()
        sc.append(p.numpy().ravel()[mm]); lb.append(gt.numpy().ravel()[mm])
    sc = np.concatenate(sc) if sc else np.zeros(0); lb = np.concatenate(lb) if lb else np.zeros(0, bool)
    if len(sc) > max_px:
        i = rng.choice(len(sc), max_px, replace=False); sc, lb = sc[i], lb[i]
    return dict(loss=tot_loss / max(n, 1), iou=inter / union if union else float("nan"), auc=auc(sc, lb),
                iou_built=bi / bu if bu else float("nan"), n=n)


def augment(x, y, m):
    if torch.rand(1) < 0.5:
        x, y, m = x.flip(-1), y.flip(-1), m.flip(-1)
    if torch.rand(1) < 0.5:
        x, y, m = x.flip(-2), y.flip(-2), m.flip(-2)
    k = int(torch.randint(0, 4, (1,)))
    return x.rot90(k, (-2, -1)), y.rot90(k, (-2, -1)), m.rot90(k, (-2, -1))


def export_onnx(model, path, in_ch, size=128):
    import onnxruntime as ort
    model.eval()
    dummy = torch.randn(1, in_ch, size, size)
    torch.onnx.export(model, dummy, path, opset_version=17, input_names=["x"], output_names=["logit"],
                      dynamic_axes={"x": {0: "n", 2: "h", 3: "w"}, "logit": {0: "n", 2: "h", 3: "w"}}, dynamo=False)
    sess = ort.InferenceSession(path, providers=["CPUExecutionProvider"])
    ref = model(dummy).detach().numpy()
    got = sess.run(None, {"x": dummy.numpy()})[0]
    err = float(np.abs(ref - got).max())
    assert err < 1e-3, f"ONNX difere do PyTorch (erro {err})"
    return err


def train(data, out, epochs=40, hours=5.0, bs=16, lr=2e-3, patience=6, seed=0, base=16, levels=4, threads=None):
    set_seed(seed)
    if threads:
        torch.set_num_threads(threads)
    os.makedirs(out, exist_ok=True)
    norm = json.load(open(os.path.join(data, "norm.json")))
    names = [c["name"] for c in norm["channels"]]
    Xtr, Ytr, Mtr = load_split(os.path.join(data, "train.npz"))
    Xva, Yva, Mva = load_split(os.path.join(data, "val.npz"))
    built_ch = names.index("lc_built") if "lc_built" in names else None
    built_thr = None
    if built_ch is not None:
        c = norm["channels"][built_ch]; built_thr = (0.1 - c["mean"]) / c["std"]
    model = UNet(Xtr.shape[1], base, levels)
    log.info("U-Net: %d parâmetros, %d recortes de treino, %d de validação", n_params(model), len(Xtr), len(Xva))
    opt = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=max(epochs, 1))
    best, best_ep, wait, hist = float("inf"), -1, 0, []
    t0 = time.time(); g = torch.Generator().manual_seed(seed)
    for ep in range(epochs):
        model.train(); perm = torch.randperm(len(Xtr), generator=g); tl = 0.0
        for k in range(0, len(Xtr), bs):
            i = perm[k:k + bs]
            x, y, m = augment(Xtr[i], Ytr[i], Mtr[i])
            opt.zero_grad(); l = loss_fn(model(x), y, m); l.backward(); opt.step(); tl += float(l) * len(i)
        sched.step()
        ev = evaluate(model, Xva, Yva, Mva, built_thr, built_ch)
        hist.append(dict(epoch=ep, train_loss=tl / len(Xtr), **{f"val_{k}": v for k, v in ev.items()}))
        log.info("época %d: treino %.4f, val %.4f, IoU %.3f, AUC %.3f", ep, tl / len(Xtr), ev["loss"], ev["iou"], ev["auc"])
        if ev["loss"] < best - 1e-4:
            best, best_ep, wait = ev["loss"], ep, 0
            torch.save(model.state_dict(), os.path.join(out, "model.pt"))
        else:
            wait += 1
        if wait >= patience or (time.time() - t0) > hours * 3600:
            log.info("parando na época %d (%s)", ep, "paciência" if wait >= patience else "tempo")
            break
    model.load_state_dict(torch.load(os.path.join(out, "model.pt")))
    metrics = dict(model_version="unet-v1", params=n_params(model), base=base, levels=levels, seed=seed,
                   best_epoch=best_ep, minutes=round((time.time() - t0) / 60, 1), channels=names,
                   val=evaluate(model, Xva, Yva, Mva, built_thr, built_ch), history=hist)
    gp = os.path.join(data, "guaiba.npz")
    if os.path.exists(gp):
        Xg, Yg, Mg = load_split(gp)
        if len(Xg):
            metrics["guaiba"] = evaluate(model, Xg, Yg, Mg, built_thr, built_ch)
    metrics["onnx_max_abs_err"] = export_onnx(model, os.path.join(out, "model.onnx"), Xtr.shape[1])
    with open(os.path.join(out, "metrics.json"), "w") as f:
        json.dump(metrics, f, indent=2)
    shutil.copy(os.path.join(data, "norm.json"), os.path.join(out, "norm.json"))
    return metrics


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="out/dataset")
    ap.add_argument("--out", default="out/model")
    ap.add_argument("--epochs", type=int, default=40)
    ap.add_argument("--hours", type=float, default=5.0)
    ap.add_argument("--bs", type=int, default=16)
    ap.add_argument("--lr", type=float, default=2e-3)
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    m = train(a.data, a.out, a.epochs, a.hours, a.bs, a.lr, seed=a.seed)
    print(json.dumps({k: v for k, v in m.items() if k != "history"}, indent=2))


if __name__ == "__main__":
    main()
