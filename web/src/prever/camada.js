// Camada do mapa com as faixas da previsão, desenhada pela placa de vídeo. Os 10 dias vão juntos, uma vez só: trocar de dia é mudar um número,
// e a cidade inteira cabe numa imagem. Os riscos e o contorno acompanham o zoom: as faixas se distinguem também sem a cor, de longe
// e de perto.
import { DENTRO, SEM } from '../motor/fisica.js';

const VERTICES = `#version 300 es
uniform mat4 matriz; uniform float passo;
in vec3 a;       // coluna e linha do mosaico; y do mapa, a partir da origem dele
out vec2 p;
void main() { p = a.xy; gl_Position = matriz * vec4(a.x * passo, a.z, 0.0, 1.0); }`;

const PONTOS = `#version 300 es
precision highp float; precision highp int; precision highp usampler2D;
uniform usampler2D mapa; uniform int dia, n;
uniform float ponto, linha, periodo;   // em pixels do mosaico: um ponto da tela, a espessura do contorno e a distância entre os riscos
in vec2 p; out vec4 cor;

uint le(vec2 q) {
  ivec2 i = ivec2(floor(q)), t = textureSize(mapa, 0);
  return i.x < 0 || i.y < 0 || i.x >= t.x || i.y >= t.y ? 0u : texelFetch(mapa, i, 0).r;
}
int faixa(vec2 q) {                    // de longe, vários pixels caem no mesmo ponto da tela: vale a faixa mais grave
  int m = 0;
  for (int a = 0; a < n; a++) for (int b = 0; b < n; b++) {
    uint v = le(q + (vec2(a, b) - float(n - 1) / 2.0) * ponto / float(n));
    if ((v & ${DENTRO}u) != 0u) m = max(m, int((v >> uint(2 * dia)) & 3u));
  }
  return m;
}
vec4 rgba(float r, float g, float b, float a) { return vec4(vec3(r, g, b) / 255.0 * a, a); }

void main() {
  int c = faixa(p);
  if (c == 0) {
    uint v = le(p);
    if ((v & ${DENTRO}u) == 0u || (v & ${SEM}u) == 0u) discard;
    cor = mod(p.x - p.y, periodo) < periodo / 4.0 ? rgba(71.0, 85.0, 105.0, 0.7) : rgba(100.0, 116.0, 139.0, 0.25);   // sem previsão
    return;
  }
  bool beira = faixa(p + vec2(linha, 0)) < c || faixa(p - vec2(linha, 0)) < c || faixa(p + vec2(0, linha)) < c || faixa(p - vec2(0, linha)) < c;
  if (c == 3) cor = beira ? rgba(110.0, 10.0, 10.0, 1.0) : rgba(200.0, 24.0, 24.0, 0.74);
  else if (c == 2) cor = beira ? rgba(180.0, 60.0, 8.0, 1.0) : rgba(249.0, 115.0, 22.0, 0.66);
  else cor = beira ? rgba(146.0, 90.0, 5.0, 0.95) : mod(p.x + p.y, periodo) < periodo / 3.0 ? rgba(202.0, 138.0, 4.0, 0.95) : rgba(250.0, 204.0, 21.0, 0.3);
}`;

const FATIA = 64; // linhas do mosaico entre duas fileiras de vértices: a projeção do mapa não é reta de norte a sul
const yDoMapa = (lat) => (180 - (180 / Math.PI) * Math.log(Math.tan(Math.PI / 4 + (lat * Math.PI) / 360))) / 360;

/** mosaico: { r, c, h, w, dados }, do areas.js; grade: { oeste, norte, res }. O dia se escolhe em camada.dia. */
export function criaCamada(id, m, { oeste, norte, res }) {
  let mapa = null, gl = null, programa = null, vao = null, memoria = null, textura = null, u = null;
  const x0 = (180 + oeste + m.c * res) / 360, y0 = yDoMapa(norte - m.r * res), passo = res / 360, fileiras = Math.ceil(m.h / FATIA) + 1;

  function monta() {
    const compila = (tipo, fonte) => { const s = gl.createShader(tipo); gl.shaderSource(s, fonte); gl.compileShader(s); return s; };
    programa = gl.createProgram();
    gl.attachShader(programa, compila(gl.VERTEX_SHADER, VERTICES)); gl.attachShader(programa, compila(gl.FRAGMENT_SHADER, PONTOS)); gl.linkProgram(programa);
    if (!gl.getProgramParameter(programa, gl.LINK_STATUS)) throw new Error(`O mapa da previsão não pôde ser desenhado. ${gl.getProgramInfoLog(programa) || ''}`);
    u = Object.fromEntries(['matriz', 'passo', 'mapa', 'dia', 'n', 'ponto', 'linha', 'periodo'].map((k) => [k, gl.getUniformLocation(programa, k)]));
    const v = new Float32Array(fileiras * 6);
    for (let i = 0; i < fileiras; i++) { const y = Math.min(i * FATIA, m.h), z = yDoMapa(norte - (m.r + y) * res) - y0; v.set([0, y, z, m.w, y, z], 6 * i); }
    vao = gl.createVertexArray(); gl.bindVertexArray(vao);
    memoria = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, memoria); gl.bufferData(gl.ARRAY_BUFFER, v, gl.STATIC_DRAW);
    const a = gl.getAttribLocation(programa, 'a'); gl.enableVertexAttribArray(a); gl.vertexAttribPointer(a, 3, gl.FLOAT, false, 0, 0);
    gl.bindVertexArray(null);
    textura = gl.createTexture(); gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, textura);
    gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, false); gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, false); gl.pixelStorei(gl.UNPACK_ALIGNMENT, 4);
    for (const [k, x] of [['MIN_FILTER', 'NEAREST'], ['MAG_FILTER', 'NEAREST'], ['WRAP_S', 'CLAMP_TO_EDGE'], ['WRAP_T', 'CLAMP_TO_EDGE']]) gl.texParameteri(gl.TEXTURE_2D, gl[`TEXTURE_${k}`], gl[x]);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.R32UI, m.w, m.h, 0, gl.RED_INTEGER, gl.UNSIGNED_INT, m.dados);
  }

  return {
    id, type: 'custom', renderingMode: '2d', dia: 0,
    onAdd(qual, contexto) { mapa = qual; gl = contexto; programa = null; },
    onRemove() { if (programa) { gl.deleteProgram(programa); gl.deleteTexture(textura); gl.deleteBuffer(memoria); gl.deleteVertexArray(vao); programa = null; } },
    render(_, { defaultProjectionData: { mainMatrix: M } }) {
      if (!programa) monta(); // aqui, e não no onAdd: depois do render o MapLibre refaz o estado do WebGL que mudamos
      const local = Float32Array.from(M); // a origem vai para a matriz com a precisão inteira: de perto, 32 bits não bastam para o mundo todo
      for (let k = 0; k < 4; k++) local[12 + k] = M[k] * x0 + M[4 + k] * y0 + M[12 + k];
      const tela = mapa.getCanvas(), densidade = tela.width / tela.clientWidth, porPonto = 1 / (passo * 512 * 2 ** mapa.getZoom()); // pixels do mosaico num ponto de CSS
      gl.useProgram(programa); gl.bindVertexArray(vao); gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, textura);
      gl.uniformMatrix4fv(u.matriz, false, local); gl.uniform1f(u.passo, passo); gl.uniform1i(u.mapa, 0); gl.uniform1i(u.dia, this.dia);
      gl.uniform1f(u.ponto, porPonto / densidade); gl.uniform1i(u.n, Math.min(3, Math.max(1, Math.ceil(porPonto / densidade))));
      gl.uniform1f(u.linha, Math.min(porPonto * 0.9, 3)); // até 90 m: de longe, o contorno não cobre a faixa
       gl.uniform1f(u.periodo, 2 ** Math.round(Math.log2(8 * porPonto)));
      gl.drawArrays(gl.TRIANGLE_STRIP, 0, 2 * fileiras);
      gl.bindVertexArray(null);
    },
  };
}
