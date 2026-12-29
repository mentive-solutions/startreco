// Roda o motor do site (web/src/motor/fisica.js) no Node, para o test_motor_js.py comparar com o Python.
// node motor_node.mjs pasta: lê caso.json, {linha}_{coluna}.bin e niveis.bin e grava classes.bin (um byte por pixel, dia a dia)
import { readFileSync, writeFileSync } from 'node:fs';
import { gunzipSync } from 'node:zlib';
import * as F from '../../web/src/motor/fisica.js';

const pasta = process.argv[2], caso = JSON.parse(readFileSync(`${pasta}/caso.json`, 'utf8')), { quadro: [r0, c0], regras, grade, trechos, dias } = caso;
const le = (n) => new Uint8Array(gunzipSync(readFileSync(`${pasta}/${n}`)));
const lad = F.ladrilhosDoQuadro(r0, c0).filter(([i, j]) => caso.ladrilhos.includes(`${i}_${j}`)).map(([i, j]) => [i, j, le(`${i}_${j}.bin`)]);
const b = le('niveis.bin'), t0 = performance.now();
const q = F.monta(lad.map(([i, j, x]) => [i, j, F.abre(x)]), r0, c0), passo = F.passoCm(grade, r0), mem = F.memoria(q, regras.limiar);
const classes = Array.from({ length: dias }, (_, d) => F.preve(q, new Uint16Array(b.buffer, b.byteOffset + 2 * d * trechos, trechos), regras, passo, mem));
const ms = performance.now() - t0;
writeFileSync(`${pasta}/classes.bin`, Buffer.concat(classes));
console.log(JSON.stringify({ ms, passo, km2: classes.map((c) => F.areas(c, passo)) }));