"""U-Net pequena do StarTreco: suscetibilidade estática a inundação (onde a água costuma chegar).

Entrada: canais de dataset.CHANNELS normalizados (N, C, H, W). Saída: logit por pixel (N, 1, H, W).
A chuva não entra aqui; entra depois, na camada física (startreco/physics.py).
"""
import torch
from torch import nn


def block(cin, cout):
    return nn.Sequential(
        nn.Conv2d(cin, cout, 3, padding=1, bias=False), nn.BatchNorm2d(cout), nn.ReLU(inplace=True),
        nn.Conv2d(cout, cout, 3, padding=1, bias=False), nn.BatchNorm2d(cout), nn.ReLU(inplace=True),
    )


class UNet(nn.Module):
    def __init__(self, in_ch=18, base=16, levels=4):
        super().__init__()
        ch = [base * 2 ** k for k in range(levels)]
        self.down = nn.ModuleList()
        c = in_ch
        for k in ch:
            self.down.append(block(c, k)); c = k
        self.pool = nn.MaxPool2d(2)
        self.mid = block(ch[-1], ch[-1] * 2)
        self.up = nn.ModuleList(); self.dec = nn.ModuleList()
        c = ch[-1] * 2
        for k in reversed(ch):
            self.up.append(nn.ConvTranspose2d(c, k, 2, stride=2))
            self.dec.append(block(2 * k, k)); c = k
        self.head = nn.Conv2d(c, 1, 1)

    def forward(self, x):
        skips = []
        for d in self.down:
            x = d(x); skips.append(x); x = self.pool(x)
        x = self.mid(x)
        for u, d, s in zip(self.up, self.dec, reversed(skips)):
            x = d(torch.cat([u(x), s], 1))
        return self.head(x)


def n_params(m):
    return sum(p.numel() for p in m.parameters())
