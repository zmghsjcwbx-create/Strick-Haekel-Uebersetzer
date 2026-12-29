const C="maschen-6.8",B="bausteine-1";   // B nur hochzählen, wenn sich im Ordner „bausteine“ etwas ändert
const SHELL=["./","index.html","manifest.webmanifest","icon-192.png","icon-512.png"],SCHRIFT=["nunito.woff2","nunito-ext.woff2","fraunces.woff2","fraunces-ext.woff2"];
// Leseprogramme für Fotos und PDF: Das Gerät legt sie sich nach dem Start still zurecht, falls die Verbindung einmal fehlt
const LESEN=["tesseract.min.js","worker.min.js","tesseract-core-simd-lstm.wasm.js","eng.traineddata.gz","fra.traineddata.gz","nld.traineddata.gz","deu.traineddata.gz","pdf.min.js","pdf.worker.min.js"];
const hole=l=>caches.open(B).then(c=>Promise.all(l.map(n=>c.match("bausteine/"+n).then(h=>h||c.add("bausteine/"+n)).catch(()=>{}))));
self.addEventListener("install",e=>{e.waitUntil(Promise.all([caches.open(C).then(c=>c.addAll(SHELL)),hole(SCHRIFT)]).then(()=>self.skipWaiting()))});
self.addEventListener("activate",e=>{e.waitUntil(caches.keys().then(k=>Promise.all(k.filter(x=>x!==C&&x!==B).map(x=>caches.delete(x)))).then(()=>self.clients.claim()))});
self.addEventListener("message",e=>{if(e.data==="bausteine")e.waitUntil(hole(LESEN))});
self.addEventListener("fetch",e=>{
  const r=e.request,u=new URL(r.url);
  if(r.method!=="GET"||u.origin!==location.origin)return;
  const store=n=>res=>{if(res&&res.ok){const cp=res.clone();caches.open(n).then(c=>c.put(r,cp))}return res};
  // Bausteine ändern sich nie: erst Gerät. Alles andere: erst Netz (damit Updates ankommen), sonst Gerät
  e.respondWith(/\/bausteine\//.test(u.pathname)
    ?caches.match(r).then(h=>h||fetch(r).then(store(B)))
    :fetch(r).then(store(C)).catch(()=>caches.match(r)));
});
