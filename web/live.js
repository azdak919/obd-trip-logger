"use strict";
const $ = id => document.getElementById(id);
const charts = new TelemetryCharts($("charts"), {readout:"latest", endDot:true});
const groups = {
  "Moteur": {SPEED:"Vitesse", RPM:"Régime moteur", ENGINE_LOAD:"Charge moteur", ABSOLUTE_LOAD:"Charge absolue",
    CONTROL_MODULE_VOLTAGE:"Tension du calculateur", TIMING_ADVANCE:"Avance à l’allumage", RUN_TIME:"Temps moteur"},
  "Températures": {AMBIANT_AIR_TEMP:"Air extérieur", INTAKE_TEMP:"Air d’admission", COOLANT_TEMP:"Liquide de refroidissement",
    OIL_TEMP:"Huile moteur", CATALYST_TEMP_B1S1:"Catalyseur"},
  "Air et carburant": {FUEL_LEVEL:"Réservoir", MAF:"Débit d’air", INTAKE_PRESSURE:"Pression d’admission",
    BAROMETRIC_PRESSURE:"Pression atmosphérique", SHORT_FUEL_TRIM_1:"Correction à court terme",
    LONG_FUEL_TRIM_1:"Correction à long terme", COMMANDED_EQUIV_RATIO:"Rapport d’équivalence demandé"},
  "Accélérateur": {THROTTLE_POS:"Papillon", THROTTLE_POS_B:"Papillon B", THROTTLE_ACTUATOR:"Commande du papillon",
    RELATIVE_THROTTLE_POS:"Ouverture relative", ACCELERATOR_POS_D:"Pédale D", ACCELERATOR_POS_E:"Pédale E",
    RELATIVE_ACCEL_POS:"Position relative de la pédale"},
  "Antipollution": {O2_B1S1:"Sonde O₂ en amont", O2_B1S2:"Sonde O₂ en aval", O2_S1_WR_VOLTAGE:"Sonde large bande · tension",
    O2_S1_WR_CURRENT:"Sonde large bande · courant", COMMANDED_EGR:"Commande EGR", EGR_ERROR:"Écart EGR",
    EVAPORATIVE_PURGE:"Purge des vapeurs", EVAP_VAPOR_PRESSURE_ABS:"Pression absolue EVAP"},
  "Historique": {DISTANCE_W_MIL:"Distance avec voyant moteur", RUN_TIME_MIL:"Durée avec voyant moteur",
    WARMUPS_SINCE_DTC_CLEAR:"Cycles depuis l’effacement", DISTANCE_SINCE_DTC_CLEAR:"Distance depuis l’effacement",
    TIME_SINCE_DTC_CLEARED:"Durée depuis l’effacement"}
};
const labels = Object.assign({}, ...Object.values(groups));
const categories = {};
for (const [category, fields] of Object.entries(groups)) {
  for (const name of Object.keys(fields)) categories[name] = category;
  $("group").add(new Option(category, category));
}
const node = (tag, content, cls="") => {
  const el = document.createElement(tag);
  el.className = cls;
  el.textContent = content;
  return el;
};
const num = TelemetryCharts.formatNumber;
const duration = s => [Math.floor(s/3600), Math.floor(s/60)%60, Math.floor(s)%60].map(n=>String(n).padStart(2,"0")).join(":");
const fold = s => s.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
let data, busy = false, windowS = 300, view = "overview", lastPlot;
function theme(dark) {
  document.documentElement.dataset.theme = dark ? "dark" : "light";
  $("theme").textContent = dark ? "Mode jour" : "Mode nuit";
  $("theme").setAttribute("aria-pressed", dark);
}
theme(localStorage.getItem("obd-theme") !== "light");
$("theme").onclick = () => {
  theme(document.documentElement.dataset.theme !== "dark");
  localStorage.setItem("obd-theme",document.documentElement.dataset.theme);
};
function metric(label, value, unit="") {
  const item = node("div","","metric");
  item.append(node("span", label), node("strong",value), node("small",unit));
  return item;
}
function current(s) {
  return s?.values.at(-1) ?? null;
}
function stats(s) {
  const valid=s.values.filter(Number.isFinite);
  return valid.length ? [Math.min(...valid),valid.reduce((a,b)=>a+b,0)/valid.length,Math.max(...valid)] : [null,null,null];
}
function spark(s) {
  const svg=document.createElementNS("http://www.w3.org/2000/svg","svg");
  svg.setAttribute("viewBox","0 0 160 32");
  svg.setAttribute("preserveAspectRatio","none");
  svg.setAttribute("aria-hidden","true");
  const [lo,,hi]=stats(s);
  if(lo===null) return svg;
  const path=document.createElementNS(svg.namespaceURI,"path");
  let d="", move=true;
  const times=data.chart.times;
  const span=times.at(-1)-times[0] || 1;
  for (let i=0;i<s.values.length;i++) {
    const v=s.values[i];
    if(v===null) {move=true; continue;}
    if(times[i]-times[i-1]>10000) move=true;
    d+=(move?"M":"L")+((times[i]-times[0])*160/span).toFixed(1)+" "+(hi===lo ? 16 : 29-(v-lo)*26/(hi-lo)).toFixed(1);
    move=false;
  }
  path.setAttribute("d",d);
  svg.append(path);
  return svg;
}
function changeView(next) {
  view=next;
  for (const b of $("views").children) {
    b.setAttribute("aria-pressed",b.dataset.view===view);
    $(b.dataset.view).hidden=b.dataset.view!==view;
  }
  lastPlot=null;
  charts.userZoomed=false;
  renderSeries();
}
function renderSeries() {
  const series=data?.chart?.series || [];
  const q=fold($("search").value.trim());
  const exact=series.some(s=>fold(s.name)===q);
  const selected=series.filter(s=>(!$("group").value || categories[s.name]===$("group").value)
    && (exact ? fold(s.name)===q : fold(s.label+" "+s.name).includes(q)));
  $("count").textContent=selected.length+" / "+series.length;
  $("empty").hidden=selected.length>0;
  $("empty").textContent=series.length?"Aucune mesure ne correspond au filtre.":"En attente des premières mesures…";
  const key=[view,data?.trip?.csv,data?.trip?.rows,windowS,...selected.map(s=>s.name)].join(":");
  if (key===lastPlot) return;
  lastPlot=key;
  if (view==="charts") {
    if(data?.chart) charts.update({...data.chart,series:selected});
  } else if (view==="table") {
    $("values").replaceChildren(...selected.map(s=>{
      const row=node("tr","");
      row.append(node("td",s.label),...[current(s),...stats(s)].map(v=>node("td",num(v,s.digits))),node("td",s.unit));
      return row;
    }));
  } else {
    const sections=[];
    for (const title of [...Object.keys(groups),"Autres"]) {
      const items=selected.filter(s=>(categories[s.name] || "Autres")===title);
      if(!items.length) continue;
      const grid=node("div","","sensor-grid");
      for(const s of items) {
        const card=node("button","","sensor");
        card.title=s.name+" · Afficher la courbe";
        card.dataset.pid=s.name;
        card.append(metric(s.label,num(current(s),s.digits),s.unit),spark(s));
        card.onclick=()=>{
          $("group").value="";
          $("search").value=s.name;
          changeView("charts");
          $("charts").scrollIntoView({block:"center"});
        };
        grid.append(card);
      }
      sections.push(node("h3",title),grid);
    }
    const focus=document.activeElement?.dataset.pid;
    $("overview").replaceChildren(...sections);
    if(focus) Array.from($("overview").querySelectorAll("button")).find(b=>b.dataset.pid===focus)?.focus({preventScroll:true});
  }
}
function renderTest(test,ready) {
  $("actions").hidden=!test;
  if(!test) return;
  $("record").disabled=busy || (!test.active && !ready);
  $("record").dataset.active=String(test.active);
  $("record").textContent=busy?"En cours…":test.active?"Arrêter l’essai":"Démarrer l’essai";
  $("timer").textContent=test.active?duration(Math.max(0,Date.now()/1000-test.started)):"";
  $("downloads").hidden=!test.files.length;
  for(const a of $("downloads").querySelectorAll("a")){
    a.hidden=!test.files.some(name=>name.endsWith({csv:".csv",report:".html",summary:".md"}[a.pathname.split("/").pop()]));
  }
}
function render() {
  const s=data.status || {}, t=data.trip;
  const ready=s.state==="logging" && data.age_s!==null && data.age_s<=10;
  $("app").classList.toggle("stale",!ready);
  $("vehicle").textContent=data.vehicle || "Tableau de bord OBD";
  $("source").textContent=(s.protocol || "Connexion au véhicule…")+(ready?"  ·  Dernière lecture il y a "+num(data.age_s,0)+" s":"");
  $("state").dataset.status=ready?"ok":"flag";
  $("state").textContent=ready?"En direct":({reconnecting:"Reconnexion",stopped:"Arrêté",error:"Erreur",logging:"Mesures en retard"})[s.state] || "En attente";
  renderTest(data.roadTest,ready);
  if(!t) return;
  $("facts").replaceChildren(metric("Trajet",duration(t.duration_s)),metric("Distance",num(t.distance_km,2),"km"),
    metric("Relevés",num(t.rows,0)),metric("Intervalle",t.rate_hz?num(1/t.rate_hz,1):"–","s"));
  const series=data.chart.series;
  for(const item of series){
    item.label=labels[item.name] || item.label;
    if(item.unit==="rpm") item.unit="tr/min";
  }
  const byName=Object.fromEntries(series.map(item=>[item.name,item]));
  $("instruments").replaceChildren(...["SPEED","RPM","AMBIANT_AIR_TEMP","INTAKE_TEMP","COOLANT_TEMP","OIL_TEMP"].map(name=>{
    const item=byName[name];
    return metric(labels[name],ready && item ? num(current(item),item.digits):"–",item?.unit || (name==="SPEED"?"km/h":name==="RPM"?"tr/min":"°C"));
  }));
  const outside=current(byName.AMBIANT_AIR_TEMP),intake=current(byName.INTAKE_TEMP);
  $("temps").textContent=ready && outside!==null && intake!==null?
    "Admission − extérieur   "+(intake>outside?"+":"")+num(intake-outside,0)+" °C   ·   Mesures des sondes de la voiture":
    ready?"Température extérieure indisponible":"En attente de données récentes du véhicule.";
  const checkLabels={ltft:"Correction à long terme · moyenne",coolant:"Liquide de refroidissement · maximum",voltage:"Tension moteur en marche · minimum"};
  $("checks").replaceChildren(...data.checks.map(c=>{
    const card=node("div","","card check");
    const label=node("span",{ok:"Dans la plage",flag:"À vérifier",missing:"Indisponible"}[c.status],"status");
    label.dataset.status=c.status;
    card.append(node("h3",checkLabels[c.key]),node("p",c.status==="missing"?"–":c.value_text.replace(/^(mean|max|min) /,"").replace(".",","),"value"),label,
      node("span","  "+c.limit_text.replace("limit","limite"),"limit"));
    return card;
  }));
  const info=[];
  if(s.protocol?.startsWith("BlueDriver")) info.push("BlueDriver · Mesures en direct uniquement. Codes de panne non lus.");
  else for(const [field,label] of [["dtcs_start","Codes mémorisés"],["pending_start","Codes en attente"],["dtcs_end","Codes à la fin"],["pending_end","En attente à la fin"]]){
    if(field.endsWith("end") && !s[field]) continue;
    info.push(label+" · "+((s[field]?.map(c=>c.join(" ")).join(", ") ?? "Non lus") || "Aucun"));
  }
  if(s.unsupported?.length) info.push("Non pris en charge · "+s.unsupported.map(n=>labels[n] || n).join(", "));
  if(s.reconnects) info.push("Reconnexions · "+s.reconnects);
  if(t.moving_avg_kmh!==null) info.push("Vitesse moyenne en mouvement · "+num(t.moving_avg_kmh,1)+" km/h");
  if(t.fuel_used_pct!==null) info.push("Variation de la jauge · "+num(-t.fuel_used_pct,1)+" %");
  $("codes").replaceChildren(...info.map(text=>node("p",text)));
  $("file").textContent="Journal continu · "+t.csv+" · Les essais sont enregistrés séparément.";
  renderSeries();
}
$("record").onclick=async()=>{
  const action=data.roadTest.active?"stop":"start";
  busy=true;
  renderTest(data.roadTest,false);
  $("feedback").textContent="";
  try {
    const result=await fetch("/api/test/"+action,{method:"POST",headers:{"X-OBD-Action":"road-test"}});
    if(!result.ok) throw new Error(await result.text());
    data.roadTest=await result.json();
    $("feedback").textContent=action==="stop"?"Essai sauvegardé. Le suivi en direct continue.":"Essai en cours. Laissez le terminal ouvert.";
  }catch(e){$("feedback").textContent=e.message;}
  finally{busy=false;render();}
};
for(const el of $("views").children) el.onclick=()=>changeView(el.dataset.view);
for(const el of $("windows").children) el.onclick=()=>{
  windowS=Number(el.dataset.window);
  charts.userZoomed=false;
  for(const b of $("windows").children) b.setAttribute("aria-pressed",b===el);
  poll();
};
$("search").oninput=$("group").onchange=()=>{charts.userZoomed=false;renderSeries();};
let generation=0;
async function poll(){
  const ticket=++generation;
  try {
    const result=await fetch("/api/live?window="+windowS,{cache:"no-store"});
    if(!result.ok) throw new Error(result.statusText);
    const snapshot=await result.json();
    if(ticket!==generation) return;
    data=snapshot;
    render();
  }catch(error){
    if(ticket!==generation) return;
    $("state").textContent="Hors ligne";
    $("state").dataset.status="critical";
    $("app").classList.add("stale");
    $("record").disabled=true;
    $("source").textContent="Connexion au tableau de bord interrompue";
    console.error(error);
  }
}
poll();
setInterval(poll,1000);
