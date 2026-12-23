"""Página estática de la fase 1 (data/procesado/salgo.html): #salir, #estacion y #rutas.

Lleva adentro la red troncal y dual de un día y el enrutador (`enrutador.js`): responde cualquier par de
estaciones sin internet ni servidor (D-031).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

PLANTILLA = r"""<!DOCTYPE html>
<html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>¿A qué hora salgo?</title>
<style>
:root{color-scheme:light dark;--f:#fff;--t:#17191c;--s:#5c6470;--l:#dfe3e8;--a:#b3261e}
@media(prefers-color-scheme:dark){:root{--f:#14161a;--t:#eceff3;--s:#a0a8b4;--l:#2d323a;--a:#ff8a80}}
*{box-sizing:border-box}body{margin:0;background:var(--f);color:var(--t);font:17px/1.5 system-ui,sans-serif}
main,nav,footer{max-width:34rem;margin:0 auto;padding:0 1.1rem}
nav{display:flex;gap:1.2rem;padding-top:1rem}nav a{color:var(--s);text-decoration:none;padding:.5rem 0}
nav a[aria-current]{color:var(--t);font-weight:600;border-bottom:2px solid var(--a)}
h1{font-size:1.45rem;line-height:1.25;margin:1.6rem 0 1rem}label{display:block;color:var(--s);font-size:.9rem}
select,input{font:inherit;width:100%;padding:.7rem;margin:.2rem 0 .9rem;border:1px solid var(--l);border-radius:.5rem;background:var(--f);color:var(--t)}
.hora{font-size:4rem;font-weight:700;line-height:1;margin:1.2rem 0 .4rem;font-variant-numeric:tabular-nums}
ol{padding-left:1.2rem}.s,footer{color:var(--s);font-size:.92rem}footer{border-top:1px solid var(--l);margin-top:2.5rem;padding-top:1rem;padding-bottom:2rem}
table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}td,th{text-align:left;padding:.5rem 0;border-bottom:1px solid var(--l)}td+td,th+th{text-align:right}
svg{width:100%;height:auto}rect{fill:var(--a)}svg text{fill:var(--s);font-size:11px}
</style></head><body>
<nav><a href="#salir">Salir</a><a href="#estacion">Estación</a><a href="#rutas">Rutas</a></nav>
<main></main><footer></footer>
<script type="application/json" id="d">__DATOS__</script>
<script>
__ENRUTADOR__
</script>
<script>
const D=JSON.parse(document.getElementById('d').textContent),M=document.querySelector('main');
const el=(t,x,c)=>{const n=document.createElement(t);if(x!=null)n.textContent=x;if(c)n.className=c;return n};
const enMin=s=>Math.ceil(s/60),min=s=>enMin(s)+' min',corto=x=>x.split(' - ')[0],R=abrirRed(D.red);
const hhmm=s=>[s/3600,s%3600/60].map(x=>String(Math.floor(x)).padStart(2,'0')).join(':');
const nombre=s=>R.estaciones[R.estacion[s]].nombre;
function elegir(titulo,ops,valor,alCambiar){const l=el('label',titulo),s=el('select');
 ops.forEach(([v,x])=>{const o=el('option',x);o.value=v;s.append(o)});s.value=valor;s.onchange=()=>alCambiar(s.value);l.append(s);return l}
const orden=R.estaciones.map((e,i)=>[i,e.nombre]).filter(([i])=>R.estaciones[i].estacion&&R.andenes[i].some(s=>R.pasan[s].length)).sort((a,b)=>a[1].localeCompare(b[1],'es'));
const donde=id=>Math.max(0,R.estaciones.findIndex(e=>e.id===id));
let ori=donde(D.inicio.origen),des=donde(D.inicio.destino),llegar=D.inicio.llegar;
const estacion=(titulo,v,f)=>elegir(titulo,orden,v,x=>{f(+x);pintar()});
const V={
 salir(){M.append(el('h1','¿A qué hora salgo?'));
  M.append(estacion('Desde',ori,v=>ori=v),estacion('Hasta',des,v=>des=v));
  const l=el('label','Llegar antes de'),h=el('input');h.type='time';h.value=llegar;h.onchange=()=>{if(h.value){llegar=h.value;pintar()}};l.append(h);M.append(l);
  if(ori===des){M.append(el('p','Escoge dos estaciones distintas.'));return}
  const [hh,mm]=llegar.split(':').map(Number),r=responder(R,ori,des,hh*3600+mm*60);
  if(!r){M.append(el('p','No hay una respuesta con margen medido para este viaje a esa hora.'),
   el('p',`Solo se calculan rutas con buses troncales y duales, y salidas ${D.horas}. Los alimentadores y zonales todavía no están en esta página.`,'s'));return}
  M.append(el('p','Debes estar en la estación a más tardar a las','s'),el('div',hhmm(r.salida),'hora'));
  const o=el('ol');r.tramos.forEach(t=>o.append(el('li',t.tipo==='viaje'?`Bus ${R.rutas[t.ruta]}: de ${nombre(t.desde)} a ${nombre(t.hasta)}`:
   `Camina ${Math.max(1,Math.round((t.llegada-t.salida)/60))} min hasta ${nombre(t.hasta)}`)));M.append(o);
  M.append(el('p',`Según el horario llegas a las ${hhmm(r.llegada)}. Dejamos ${enMin(r.margen.espera)+enMin(r.margen.recorrido)} min de margen: ${min(r.margen.espera)} por la espera del bus y ${min(r.margen.recorrido)} por demoras en el camino.`));
  M.append(el('p','El margen sale de buses reales grabados, pero todavía no es una probabilidad comprobada de llegar a tiempo. No incluye el camino hasta la estación ni buses llenos.','s'));
 },
 estacion(){M.append(el('h1','¿Qué tan llena estará mi estación?'));
  M.append(estacion('Estación',ori,v=>ori=v));
  const e=D.demanda[R.estaciones[ori].id];
  if(!e.p50){M.append(el('p',`Todavía no se puede decir: hay ${e.dias} de los ${e.dias_minimos} días hábiles que hacen falta como mínimo.`));return}
  const n=e.p50.length,mx=Math.max(1,...e.p50),ns='http://www.w3.org/2000/svg',s=document.createElementNS(ns,'svg');s.setAttribute('viewBox','0 0 400 170');
  s.setAttribute('role','img');s.setAttribute('aria-label','Entradas por cuarto de hora');
  e.p50.forEach((v,i)=>{const b=document.createElementNS(ns,'rect'),h=140*v/mx;b.setAttribute('x',i*400/n);b.setAttribute('y',150-h);b.setAttribute('width',Math.max(1,400/n-1));b.setAttribute('height',h);s.append(b);
   if(e.franjas[i].endsWith(':00')&&+e.franjas[i].slice(0,2)%4==0){const t=document.createElementNS(ns,'text');t.setAttribute('x',i*400/n);t.setAttribute('y',166);t.textContent=e.franjas[i];s.append(t)}});
  M.append(s);const k=e.p50.indexOf(mx);
  M.append(el('p',`Lo más lleno de un día hábil normal: hacia las ${e.franjas[k]}, con unas ${Math.round(mx)} validaciones en 15 minutos.`));
  M.append(el('p','Son validaciones, no personas: quien entra sin pagar no aparece.','s'));
 },
 rutas(){M.append(el('h1','¿Cuál ruta es más confiable?'),estacion('Rutas que paran en',ori,v=>ori=v));
  M.append(el('p','En los días hábiles grabados, 9 de cada 10 esperas en el andén fueron más cortas que esto. Menos minutos es más confiable.','s'));
  const t=el('table'),h=el('tr');['Ruta','5–9 a. m.','4–8 p. m.'].forEach(x=>h.append(el('th',x)));t.append(h);
  const aqui=new Set(R.andenes[ori].flatMap(s=>R.pasan[s].map(([p])=>R.rutas[R.patrones[p].ruta])));
  D.rutas.filter(r=>aqui.has(r.nombre)).forEach(r=>{const f=el('tr');[r.nombre,r.manana?min(r.manana):'sin datos',r.tarde?min(r.tarde):'sin datos'].forEach(x=>f.append(el('td',x)));t.append(f)});M.append(t);
  if(D.comprobacion)M.append(el('p',D.comprobacion,'s'));
 }};
function pintar(){const v=V[location.hash.slice(1)]?location.hash.slice(1):'salir';M.replaceChildren();V[v]();
 document.querySelectorAll('nav a').forEach(a=>a.hash=='#'+v?a.setAttribute('aria-current','page'):a.removeAttribute('aria-current'))}
onhashchange=pintar;pintar();
const F=document.querySelector('footer');
F.append(el('p','No es un servicio oficial ni reemplaza TransMiApp o los avisos de TRANSMILENIO S.A.'),el('p',D.pie));
</script></body></html>
"""


def generar(datos: dict[str, Any]) -> str:
    # "<" escapado: ningún texto de los datos puede cerrar la etiqueta <script>.
    js = Path(__file__).with_name("enrutador.js").read_text(encoding="utf-8")
    crudo = json.dumps(datos, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    return PLANTILLA.replace("__ENRUTADOR__", js).replace("__DATOS__", crudo)
