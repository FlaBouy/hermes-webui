import {columns, letters, holes, terminalName} from './biggy-breadboard-model.js';
const color = {jumper:'#2c7569', resistor:'#b56c25', led:'#cc4a46'};
const point = t => t === 'OUT' ? [82, 83] : t === 'GND' ? [82, 182] :
  [162 + (Number(t.slice(1))-1)*30, 82 + letters.indexOf(t[0])*25];
export function draw(canvas, design, result, schematic, high) {
  const c = canvas.getContext('2d');
  c.setTransform(2,0,0,2,0,0);
  c.clearRect(0,0,550,235);
  function line(points, stroke, width=2) {
    c.beginPath(); c.strokeStyle=stroke; c.lineWidth=width; c.lineJoin='round'; c.lineCap='round';
    points.forEach(([x,y],i) => i ? c.lineTo(x,y) : c.moveTo(x,y)); c.stroke();
  }
  function label(t,x,y,ink='#263b43',size=12) {
    c.font='600 '+size+'px system-ui'; c.fillStyle=ink; c.textAlign='center'; c.fillText(t,x,y);
  }
  function dot(x,y,r,fill) {
    c.beginPath(); c.arc(x,y,r,0,2*Math.PI); c.fillStyle=fill; c.fill();
  }
  if (schematic) {
    if (result.issues.length) {label('See the connection list for the current nets.',275,116); return;}
    const y=117;
    line([[65,y],[145,y],[153,y-10],[165,y+10],[177,y-10],[189,y+10],[201,y-10],[213,y+10],[221,y],[307,y]],'#334f64',3);
    line([[307,y-15],[307,y+15],[330,y],[307,y-15]],color.led,3);
    line([[330,y-16],[330,y+16]],color.led,3); line([[330,y],[457,y],[457,y+16]],'#334f64',3);
    for(let i=0;i<3;i++) line([[442+5*i,y+16+5*i],[472-5*i,y+16+5*i]],'#334f64',2);
    line([[318,95],[329,83],[323,85]],color.led); line([[328,97],[339,85],[333,87]],color.led);
    dot(65,y,4,'#334f64'); label('Uno D'+design.pin,65,94); label(design.resistance+' Ω',184,82);
    label('LED',321,70); label('A',302,154); label('K',336,154); label('Uno GND',457,176); return;
  }
  c.fillStyle='#175e69';c.fillRect(14,46,91,163);label('UNO R3',59,66,'white');
  c.fillStyle='#eeeae0';c.fillRect(122,43,410,166);
  for(let i=1;i<=columns;i++) label(String(i),point('A'+i)[0],66);
  for(const a of letters) label(a,139,point(a+'1')[1]+4);
  for(const t of holes){const [x,y]=point(t);dot(x,y,3.6,'#a7a69e');dot(x,y,1.8,'#40484b');}
  for(const t of ['OUT','GND']){const [x,y]=point(t);dot(x,y,4,'white');label(terminalName(t,design.pin).replace('Uno ',''),x-28,y+4,'white');}
  for(const [index,p] of design.parts.entries()){
    const [x,y]=point(p.a),[xx,yy]=point(p.b);
    const middle=[(x+xx)/2,(y+yy)/2];
    if(p.type==='jumper'){
      const bend=Math.min(218,Math.max(y,yy)+13+index%3*5);
      line([[x,y],[x,bend],[xx,bend],[xx,yy]],color.jumper,3);
    }else{
      line([[x,y],[xx,yy]],'#5c5c56',2);
      c.save();c.translate(...middle);c.rotate(Math.atan2(yy-y,xx-x));
      if(p.type==='resistor'){
        c.fillStyle='#e5c892';c.fillRect(-13,-5,26,10);c.strokeStyle='#795b38';c.strokeRect(-13,-5,26,10);
      }else{dot(0,0,8,high&&!result.issues.length?'#fb6255':'#b84d4c');line([[4,-6],[4,6]],'#6c2429',2);}
      c.restore(); label(p.type==='led'?'LED':'R',middle[0],middle[1]-11);
    }
    dot(x,y,3,color[p.type]);dot(xx,yy,3,color[p.type]);
  }
}
