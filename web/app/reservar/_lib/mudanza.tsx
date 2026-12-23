import { destinoDeLosLinks } from "./direccion";

// Los links viejos siguen andando: cuando la dirección pública (RESERVAS_WEB_URL) ya es un dominio propio, lo que se abre
// en la de onrender.com (un QR impreso, un link del demo, un mail de antes) pasa a la misma página de la nueva. La web es
// estática y Render no aplica una redirección a una página que existe, así que lo hace el navegador, antes de que arranque
// la página. Va todo: la ruta, la query y lo que sigue a «#» (el código de un turno, la llave de una agenda), que nunca
// llega a un servidor.
//
// El código de una reserva hecha acá quedó guardado en este navegador para la dirección vieja, y la nueva no lo puede
// leer. Si se vuelve de pagar (/turnos/?r=…), viaja después de «#», igual que en el link del mail.
//
// Solo desde onrender.com y solo hacia una dirección propia: con la de prueba, en la compu o ya en la nueva, no hace nada.
const PASAR = `(function(s){
var a=s&&s.getAttribute("data-direccion"),l=location,h=l.hash;
if(!a||!/(^|\\.)onrender\\.com$/.test(l.hostname))return;
try{if(!h&&/^\\/turnos\\/?$/.test(l.pathname)){
var r=new URLSearchParams(l.search).get("r");
var g=r&&((JSON.parse(localStorage.getItem("aparece-reservas")||"{}").reservas||{})[r]||{}).codigo;
var c=r&&(sessionStorage.getItem("aparece-reservas-codigo:"+r)||g);
if(/^[A-Za-z0-9_-]{1,32}$/.test(r||"")&&/^[A-Za-z0-9_-]{32}$/.test(c||""))h="#r="+r+"&c="+c;
}}catch(e){}
window.aparece_mudanza=true;
l.replace(a+l.pathname+l.search+h);
})(document.currentScript)`;

export function Mudanza() {
  const { base, deprueba } = destinoDeLosLinks("");
  return <script data-direccion={deprueba ? "" : base} dangerouslySetInnerHTML={{ __html: PASAR }} />;
}
