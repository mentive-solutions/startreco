"""Grade única do StarTreco: Brasil em EPSG:4326, passo de 30 segundos de arco (~0,9 km).

Todas as camadas (dados, rótulos, previsão) usam esta grade, então qualquer pixel (i, j)
é o mesmo lugar em todos os arquivos.
"""
from dataclasses import dataclass
import numpy as np
from rasterio.transform import from_origin

RES = 1 / 120  # 30"
WEST, EAST, SOUTH, NORTH = -74.0, -34.0, -34.0, 5.5


@dataclass(frozen=True)
class Grid:
    west: float = WEST
    north: float = NORTH
    res: float = RES
    width: int = int(round((EAST - WEST) / RES))
    height: int = int(round((NORTH - SOUTH) / RES))

    @property
    def transform(self):
        return from_origin(self.west, self.north, self.res, self.res)

    @property
    def bounds(self):
        return (self.west, self.north - self.height * self.res, self.west + self.width * self.res, self.north)

    def window(self, west, south, east, north):
        """Linhas e colunas (r0, r1, c0, c1) que cobrem a caixa, recortadas à grade."""
        c0 = int(np.floor((west - self.west) / self.res)); c1 = int(np.ceil((east - self.west) / self.res))
        r0 = int(np.floor((self.north - north) / self.res)); r1 = int(np.ceil((self.north - south) / self.res))
        return max(r0, 0), min(r1, self.height), max(c0, 0), min(c1, self.width)

    def lonlat(self):
        lon = self.west + (np.arange(self.width) + 0.5) * self.res
        lat = self.north - (np.arange(self.height) + 0.5) * self.res
        return lon, lat

    def profile(self, dtype="float32", count=1, nodata=None):
        p = dict(driver="GTiff", width=self.width, height=self.height, count=count, dtype=dtype,
                 crs="EPSG:4326", transform=self.transform, tiled=True, blockxsize=512, blockysize=512,
                 compress="deflate", predictor=2 if dtype.startswith("float") else 1, BIGTIFF="IF_SAFER")
        if nodata is not None:
            p["nodata"] = nodata
        return p


GRID = Grid()

# Grade regional de 30 m (1" = 1/3600°) da Região Hidrográfica do Guaíba: a caixa da bacia (W -54,55
# S -30,81 E -49,92 N -28,14) com pelo menos 0,2° de margem, em 39 × 23 blocos de 512 px (~15 km de lado).
# Não substitui a GRID nacional; as funções recebem uma ou outra pelo argumento `grid`.
BLOCO = 512
GRID_GUAIBA = Grid(west=-55.0, north=-27.9, res=1 / 3600, width=39 * BLOCO, height=23 * BLOCO)
# Extremo sul da Bahia (rios Jucuruçu, Itanhém e Peruípe, das nascentes ao mar), o evento de teste fora do RS.
GRID_BAHIA = Grid(west=-41.0, north=-16.2, res=1 / 3600, width=14 * BLOCO, height=13 * BLOCO)
