// Enrutador RAPTOR hacia atrás y margen, en el navegador. Es la misma lógica de enrutador.py (`_buscar`
// con adelante=False, `_opciones`, `_reconstruir`) y respuesta.py (`responder`), paso por paso y con los
// mismos desempates: tests/test_red_web.py compara los dos resultados exactos. Si cambias uno, cambia el otro.
"use strict";
const CAMBIO_MIN_S = 60, RETROCESO_MAX_S = 7200, NADA = -1e9;

/** Expande el formato compacto de red_web.exportar. */
function abrirRed(d) {
  const patrones = d.patrones.map(p => {
    const n = p.paradas.length, v = p.inicios.length;
    const salidas = [], llegadas = [];
    for (let i = 0; i < n; i++) { salidas.push(new Int32Array(v)); llegadas.push(new Int32Array(v)); }
    let t0 = 0;
    for (let j = 0; j < v; j++) {
      t0 += p.inicios[j];
      const f = d.perfiles[p.perfil[j]], quieto = d.quietos[p.perfil[j]];
      let t = t0;
      for (let i = 0; i < n; i++) {
        t += f[i];
        salidas[i][j] = t;
        llegadas[i][j] = t - (quieto ? quieto[i] : 0);
      }
    }
    return { paradas: p.paradas, ruta: p.ruta, viajes: v, salidas, llegadas };
  });
  const pasan = d.estacion.map(() => []);
  patrones.forEach((p, pi) => p.paradas.forEach((s, pos) => pasan[s].push([pi, pos])));
  const andenes = d.estaciones.map(() => []);
  d.estacion.forEach((e, s) => andenes[e].push(s));
  return { ...d, patrones, pasan, andenes };
}

/** Cuántos valores del arreglo ordenado son <= x. */
function hasta(a, x) {
  let lo = 0, hi = a.length;
  while (lo < hi) { const m = (lo + hi) >> 1; if (x < a[m]) hi = m; else lo = m + 1; }
  return lo;
}

/** Opciones de salida más tardía para llegar a `destino` a más tardar en `llegar` (segundos del día). */
function atras(red, origen, destino, llegar, maxViajes) {
  const n = red.estacion.length, metas = red.andenes[origen], esMeta = new Set(metas);
  const nulos = () => new Array(n).fill(null);
  const mejorV = new Int32Array(n).fill(NADA);
  const tau = [new Int32Array(n).fill(NADA)], lista = [new Int32Array(n).fill(NADA)];
  const etiq = [nulos()], etiqV = [nulos()], etiqL = [nulos()];
  let marcadas = new Set();
  const anotar = (k, s, v, cambio, e) => {
    if (v > tau[k][s]) { tau[k][s] = v; etiq[k][s] = e; }
    v -= cambio;
    if (v > lista[k][s]) { lista[k][s] = v; etiqL[k][s] = e; marcadas.add(s); }
  };
  for (const s of red.andenes[destino]) anotar(0, s, llegar, 0, { t: "origen" });
  for (const s of red.andenes[destino])
    for (const [q, w] of red.caminatas[s]) anotar(0, q, llegar - w, 0, { t: "caminata", otra: s, w, r: 0 });
  for (let k = 1; k <= maxViajes; k++) {
    tau.push(tau[k - 1].slice()); lista.push(lista[k - 1].slice());
    etiq.push(etiq[k - 1].slice()); etiqL.push(etiqL[k - 1].slice()); etiqV.push(nulos());
    const cola = new Map();
    for (const s of [...marcadas].sort((a, b) => a - b))
      for (const [pi, pos] of red.pasan[s]) if (!cola.has(pi) || pos > cola.get(pi)) cola.set(pi, pos);
    marcadas = new Set();
    const bajadas = new Set();
    let cota = NADA;
    for (const m of metas) if (tau[k][m] > cota) cota = tau[k][m];
    for (const [pi, extremo] of cola) {
      const p = red.patrones[pi];
      let viaje = -1, posSube = -1;
      for (let pos = extremo; pos >= 0; pos--) {
        const s = p.paradas[pos];
        if (viaje >= 0) {
          const v = p.salidas[pos][viaje];
          if (v > mejorV[s] && v > cota) {
            mejorV[s] = v;
            etiqV[k][s] = { t: "viaje", pi, viaje, baja: posSube, sube: pos, r: k };
            bajadas.add(s);
            if (esMeta.has(s)) cota = v;
          }
        }
        const umbral = lista[k - 1][s];
        if (umbral === NADA) continue;
        if (viaje < 0 || umbral >= p.llegadas[pos][viaje]) {
          const j = hasta(p.llegadas[pos], umbral) - 1;
          if (j >= 0 && j > viaje) { viaje = j; posSube = pos; }
        }
      }
    }
    for (const s of [...bajadas].sort((a, b) => a - b)) {
      anotar(k, s, mejorV[s], CAMBIO_MIN_S, etiqV[k][s]);
      for (const [q, w] of red.caminatas[s]) anotar(k, q, mejorV[s] - w, 0, { t: "caminata", otra: s, w, r: k });
    }
    if (!marcadas.size) break;
  }
  const opciones = [];
  let previo = NADA;
  for (let k = 1; k < tau.length; k++) {
    let valor = NADA, meta = -1;
    for (const m of metas) if (tau[k][m] > valor) { valor = tau[k][m]; meta = m; }  // metas va en orden: gana la menor
    if (meta < 0 || valor <= previo) continue;
    const tramos = reconstruir(red, etiq, etiqV, etiqL, k, meta), viajes = tramos.filter(x => x.tipo === "viaje").length;
    if (!viajes) continue;
    opciones.push({ viajes, salida: tramos[0].salida, llegada: tramos[tramos.length - 1].llegada, tramos });
    previo = valor;
  }
  return opciones;
}

function reconstruir(red, etiq, etiqV, etiqL, k, parada) {
  const tramos = [];
  let e = etiq[k][parada], s = parada;
  while (e.t !== "origen") {
    if (e.t === "caminata") {
      tramos.push({ tipo: "caminata", desde: s, hasta: e.otra, salida: 0, llegada: e.w });
      s = e.otra;
      e = e.r > 0 ? etiqV[e.r][s] : etiq[0][s];
      continue;
    }
    const p = red.patrones[e.pi];
    tramos.push({ tipo: "viaje", desde: p.paradas[e.sube], hasta: p.paradas[e.baja], ruta: p.ruta,
      salida: p.salidas[e.sube][e.viaje], llegada: p.llegadas[e.baja][e.viaje] });
    s = p.paradas[e.baja];
    e = etiqL[e.r - 1][s];
  }
  tramos.forEach((x, i) => {
    if (x.tipo !== "caminata") return;
    const dura = x.llegada;
    if (i > 0) x.salida = tramos[i - 1].llegada;
    else if (tramos.length > 1) x.salida = tramos[1].salida - dura;
    x.llegada = x.salida + dura;
  });
  return tramos;
}

/** {recorrido, espera} en segundos, o null si algún bus no tiene margen medido a esa hora. */
function margenDe(red, op) {
  let recorrido = 0, espera = 0;
  for (const x of op.tramos) {
    if (x.tipo !== "viaje") continue;
    const h = x.salida / 3600, s = red.servicio[x.ruta];
    const m = red.margen.find(f => f.servicio === s && f.desde <= h && h < f.hasta);
    if (!m) return null;
    recorrido += Math.max(0, m.razon - 1) * (x.llegada - x.salida);
    espera += m.esperas[x.ruta] ?? m.espera;
  }
  return { recorrido: Math.ceil(recorrido), espera: Math.ceil(espera) };
}

/** La salida más tardía cuya llegada por horario más su margen no pasa de `llegar`; null si no hay. */
function responder(red, origen, destino, llegar, maxViajes = 3) {
  let limite = llegar, mejor = null;
  while (limite > llegar - RETROCESO_MAX_S) {
    const ops = atras(red, origen, destino, limite, maxViajes);
    if (!ops.length || (mejor && Math.max(...ops.map(o => o.salida)) <= mejor.salida)) break;
    for (const o of ops) {
      const m = margenDe(red, o);
      if (m && o.llegada + m.recorrido + m.espera <= llegar && (!mejor || o.salida > mejor.salida ||
          (o.salida === mejor.salida && o.viajes < mejor.viajes))) mejor = { ...o, margen: m };
    }
    limite = Math.max(...ops.map(o => o.llegada)) - 1;
  }
  return mejor;
}

if (typeof module !== "undefined") module.exports = { abrirRed, atras, responder };
