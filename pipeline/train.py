"""Treina a U-Net do StarTreco no dataset (Release dataset-v1) e exporta para ONNX.

Perda: BCE + Dice, só nos pixels da máscara. v1: alvo suave (gsw_episodic, 0 a 1), parada pela perda de
validação, limiar 0,5. v2 (--binary --pos-weight 3 --select iou): alvo binário (gsw_episodic > 0,05), peso 3
nos positivos, escolha da época e do limiar pelo melhor IoU de validação (limiar gravado em metrics.json
"threshold" e usado pela previsão). AdamW, semente fixa, limite de tempo. Métricas na validação e no Guaíba:
IoU (alvo > 0,05), AUC e acerto em área construída (lc_built > 0,1).

A 30 m (dataset_30m.py) os recortes são lidos direto da grade inteira, e no treino cada um sai deslocado ao acaso:
    python pipeline/train.py --data out/dataset30 --out out/model30 --device cuda --amp --base 32 --binary
                             --pos-weight 3 --select iou --version unet30-v1

Uso: python pipeline/train.py --data out/dataset --out out/model [--epochs 40] [--hours 5] [--device cuda]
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
THRESHOLDS = np.round(np.arange(0.05, 0.96, 0.05), 2)


def set_seed(s):
    import random
    random.seed(s); np.random.seed(s); torch.manual_seed(s)


def load_split(path):
    d = np.load(path)
    return torch.from_numpy(d["x"].astype(np.float32)), torch.from_numpy(d["y"].astype(np.float32)), \
        torch.from_numpy(d["m"].astype(np.float32))


class Recortes:
    """Recortes (n, canais, lado, lado) lidos de uma grade grande sob demanda; aceita índice por tensor ou fatia, como
    os tensores de load_split. sorteio: deslocamento máximo, em pixels, somado à origem de cada recorte."""

    def __init__(self, a, origens, size, f=None, sorteio=0, rng=None):
        self.a = a if a.ndim == 3 else a[None]
        self.o, self.size, self.f, self.sorteio, self.rng = np.asarray(origens), size, f, sorteio, rng
        self.shape = (len(self.o), self.a.shape[0], size, size)

    def __len__(self):
        return len(self.o)

    def __getitem__(self, i):
        o = self.o[i.numpy() if torch.is_tensor(i) else i]
        if self.sorteio:
            o = o + self.rng.integers(-self.sorteio, self.sorteio + 1, o.shape)
            o = np.clip(o, 0, np.array(self.a.shape[1:]) - self.size)
        v = np.stack([self.a[:, r:r + self.size, c:c + self.size] for r, c in o])
        return torch.from_numpy((self.f(v) if self.f else v).astype(np.float32))


def load_grade(data, parte, alvo="s2", sorteio=0, seed=0):
    """(X, Y, M) do dataset de 30 m. X, Y e M sorteiam os mesmos deslocamentos (mesma semente, mesma ordem de uso)."""
    t = json.load(open(os.path.join(data, "tiles.json")))
    x = np.load(os.path.join(data, "x.npy"), mmap_mode="r"); y = np.load(os.path.join(data, f"y_{alvo}.npy"))
    k = dict(treino=1, validacao=2)[parte]
    y = np.where(np.load(os.path.join(data, "divisao.npy")) == k, y, 255).astype(np.uint8)  # o recorte pode passar da divisa
    novo = lambda a, f=None: Recortes(a, t[parte], t["size"], f, sorteio, np.random.default_rng(seed))
    return novo(x), novo(y, lambda v: v == 1), novo(y, lambda v: v != 255)


def loss_fn(logit, y, m, w_dice=1.0, pos_weight=1.0, binary=False):
    if binary:
        y = (y > POS_THR).float()
    pw = torch.tensor(pos_weight, device=logit.device) if pos_weight != 1.0 else None
    bce = nn.functional.binary_cross_entropy_with_logits(logit, y, reduction="none", pos_weight=pw)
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
def evaluate(model, X, Y, M, built_idx=None, built_ch=None, bs=32, max_px=2_000_000, seed=0, thr=0.5,
             loss_kw=None, amp=False):
    model.eval()
    dev = next(model.parameters()).device  # os recortes ficam na RAM; só o lote vai para a GPU
    loss_kw = loss_kw or {}
    thrs = THRESHOLDS
    it = np.zeros(len(thrs)); un = np.zeros(len(thrs))
    inter = union = 0.0; tot_loss = 0.0; n = 0
    bi = bu = 0.0
    sc, lb = [], []
    rng = np.random.default_rng(seed)
    for k in range(0, len(X), bs):
        x, y, m = (t[k:k + bs].to(dev) for t in (X, Y, M))
        with torch.autocast(dev.type, torch.bfloat16, enabled=amp):
            lo = model(x)
        lo = lo.float()
        tot_loss += float(loss_fn(lo, y, m, **loss_kw)) * len(x); n += len(x)
        p = torch.sigmoid(lo)
        pr = (p > thr) & (m > 0); gt = (y > POS_THR) & (m > 0)
        for j, t in enumerate(thrs):
            q = (p > t) & (m > 0)
            it[j] += float((q & gt).sum()); un[j] += float((q | gt).sum())
        inter += float((pr & gt).sum()); union += float((pr | gt).sum())
        if built_ch is not None:
            b = (x[:, built_ch:built_ch + 1] > built_idx) & (m > 0)
            bi += float((pr & gt & b).sum()); bu += float(((pr | gt) & b).sum())
        mm = (m > 0).cpu().numpy().ravel()
        sc.append(p.cpu().numpy().ravel()[mm]); lb.append(gt.cpu().numpy().ravel()[mm])
    sc = np.concatenate(sc) if sc else np.zeros(0); lb = np.concatenate(lb) if lb else np.zeros(0, bool)
    if len(sc) > max_px:
        i = rng.choice(len(sc), max_px, replace=False); sc, lb = sc[i], lb[i]
    ious = np.where(un > 0, it / np.maximum(un, 1), np.nan)
    jb = int(np.nanargmax(ious)) if np.isfinite(ious).any() else 0
    return dict(loss=tot_loss / max(n, 1), iou=inter / union if union else float("nan"), auc=auc(sc, lb),
                iou_built=bi / bu if bu else float("nan"), n=n, thr=thr,
                best_thr=float(thrs[jb]), best_thr_iou=float(ious[jb]))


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


def train(data, out, epochs=40, hours=5.0, bs=16, lr=2e-3, patience=6, seed=0, base=16, levels=4, threads=None,
          version="unet-v1", binary=False, pos_weight=1.0, w_dice=1.0, select="loss", device="cpu", amp=False,
          alvo="s2"):
    """select: "loss" (perda de validação, v1) ou "iou" (melhor IoU de validação com limiar ajustado, v2).
    device: "cpu" (padrão, usado no Actions) ou "cuda". O export para ONNX é sempre conferido na CPU.
    amp: contas em bfloat16 na GPU (metade da memória, mais rápido); a perda continua em float32.
    alvo: só no dataset de 30 m, "s2" ou "todas" (dataset_30m.py)."""
    loss_kw = dict(binary=binary, pos_weight=pos_weight, w_dice=w_dice)
    set_seed(seed)
    if threads:
        torch.set_num_threads(threads)
    os.makedirs(out, exist_ok=True)
    norm = json.load(open(os.path.join(data, "norm.json")))
    names = [c["name"] for c in norm["channels"]]
    grade = os.path.exists(os.path.join(data, "x.npy"))
    if grade:
        Xtr, Ytr, Mtr = load_grade(data, "treino", alvo, sorteio=96, seed=seed)
        Xva, Yva, Mva = load_grade(data, "validacao")
    else:
        Xtr, Ytr, Mtr = load_split(os.path.join(data, "train.npz"))
        Xva, Yva, Mva = load_split(os.path.join(data, "val.npz"))
    built_ch = names.index("lc_built") if "lc_built" in names else None
    built_thr = None
    if built_ch is not None:
        c = norm["channels"][built_ch]; built_thr = (0.1 - c["mean"]) / c["std"]
    model = UNet(Xtr.shape[1], base, levels).to(device)
    log.info("U-Net: %d parâmetros, %d recortes de treino, %d de validação, em %s", n_params(model), len(Xtr), len(Xva),
             device)
    opt = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=max(epochs, 1))
    best, best_ep, wait, hist, best_thr = float("inf"), -1, 0, [], 0.5
    t0 = time.time(); g = torch.Generator().manual_seed(seed)
    for ep in range(epochs):
        model.train(); perm = torch.randperm(len(Xtr), generator=g); tl = 0.0
        for k in range(0, len(Xtr), bs):
            i = perm[k:k + bs]
            x, y, m = (t.to(device) for t in augment(Xtr[i], Ytr[i], Mtr[i]))
            opt.zero_grad()
            with torch.autocast(torch.device(device).type, torch.bfloat16, enabled=amp):
                lo = model(x)
            l = loss_fn(lo.float(), y, m, **loss_kw); l.backward(); opt.step(); tl += float(l) * len(i)
        sched.step()
        ev = evaluate(model, Xva, Yva, Mva, built_thr, built_ch, loss_kw=loss_kw, amp=amp)
        hist.append(dict(epoch=ep, train_loss=tl / len(Xtr), **{f"val_{k}": v for k, v in ev.items()}))
        log.info("época %d: treino %.4f, val %.4f, IoU %.3f (%.3f no limiar %.2f), AUC %.3f, %.0f s", ep, tl / len(Xtr),
                 ev["loss"], ev["iou"], ev["best_thr_iou"], ev["best_thr"], ev["auc"], time.time() - t0)
        score = ev["loss"] if select == "loss" else -ev["best_thr_iou"]
        if score < best - 1e-4:
            best, best_ep, wait, best_thr = score, ep, 0, ev["best_thr"]
            torch.save(model.state_dict(), os.path.join(out, "model.pt"))
        else:
            wait += 1
        if wait >= patience or (time.time() - t0) > hours * 3600:
            log.info("parando na época %d (%s)", ep, "paciência" if wait >= patience else "tempo")
            break
    model.load_state_dict(torch.load(os.path.join(out, "model.pt"), map_location=device))
    thr = best_thr if select == "iou" else 0.5
    metrics = dict(model_version=version, params=n_params(model), base=base, levels=levels, seed=seed, device=str(device),
                   best_epoch=best_ep, minutes=round((time.time() - t0) / 60, 1), channels=names,
                   threshold=thr, loss=dict(binary=binary, pos_weight=pos_weight, w_dice=w_dice), select=select,
                   amp=amp, **(dict(alvo=alvo) if grade else {}),
                   val=evaluate(model, Xva, Yva, Mva, built_thr, built_ch, thr=thr, loss_kw=loss_kw), history=hist)
    gp = os.path.join(data, "guaiba.npz")
    if os.path.exists(gp):
        Xg, Yg, Mg = load_split(gp)
        if len(Xg):
            metrics["guaiba"] = evaluate(model, Xg, Yg, Mg, built_thr, built_ch, thr=thr, loss_kw=loss_kw)
    metrics["onnx_max_abs_err"] = export_onnx(model.cpu(), os.path.join(out, "model.onnx"), Xtr.shape[1],
                                              size=Xtr.shape[-1])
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
    ap.add_argument("--version", default="unet-v1")
    ap.add_argument("--binary", action="store_true", help="alvo binário (gsw_episodic > 0,05) em vez de suave")
    ap.add_argument("--pos-weight", type=float, default=1.0)
    ap.add_argument("--w-dice", type=float, default=1.0)
    ap.add_argument("--select", choices=["loss", "iou"], default="loss")
    ap.add_argument("--patience", type=int, default=6)
    ap.add_argument("--device", choices=["cpu", "cuda"], default="cpu", help="cuda = treino na GPU do PC")
    ap.add_argument("--amp", action="store_true", help="contas em bfloat16 na GPU")
    ap.add_argument("--base", type=int, default=16, help="canais do primeiro nível da U-Net")
    ap.add_argument("--alvo", choices=["s2", "todas"], default="s2", help="só no dataset de 30 m")
    a = ap.parse_args()
    if a.device == "cuda" and not torch.cuda.is_available():
        ap.error("--device cuda: o PyTorch instalado não enxerga a GPU")
    if a.amp and a.device != "cuda":
        ap.error("--amp só vale com --device cuda")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    m = train(a.data, a.out, a.epochs, a.hours, a.bs, a.lr, patience=a.patience, seed=a.seed, version=a.version,
              base=a.base, binary=a.binary, pos_weight=a.pos_weight, w_dice=a.w_dice, select=a.select, device=a.device,
              amp=a.amp, alvo=a.alvo)
    print(json.dumps({k: v for k, v in m.items() if k != "history"}, indent=2))


if __name__ == "__main__":
    main()
